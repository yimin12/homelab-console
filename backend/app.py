"""HTTP side of the homelab dashboard: static files, JSON snapshots and a server-sent event stream.

  GET /healthz                   liveness, no auth
  GET /api/whoami                the signed-in user (from Authentik's headers)
  GET /api/admin                 admin mode: is the gate on, may this user unlock, is it unlocked
  POST /api/admin/unlock         {"password": ...} -> admin cookie (finance pages); /api/admin/lock
  POST /api/admin/passkey/options, /api/admin/passkey/unlock   the same cookie with a passkey
  POST /api/admin/passkey/register-options {"password": ...}, /api/admin/passkey/register   add one
  GET /api/topic/<name>          one snapshot, e.g. /api/topic/me
  GET /api/stream?topics=a,b     server-sent events: the current snapshot of each topic at once,
                                 then a new event whenever a topic's data changes
  GET /api/context/...           AI page 上下文 card: proxy to context-api's admin API (admins)
  POST /api/context/items/<id>/ops, /api/context/ops/<id>/cancel   queue or cancel an edit/delete (admins)
  POST /api/context/ask           问 skill: which tool + skill fit a need (context-api's advisor; admins, read only)
  GET /api/media/item?s=&p=      文件 page: the Jellyfin item of a nas-media video (admins)
  GET /api/media/hls/<id>/<sub>  文件 page: Jellyfin's HLS transcode of that item, proxied (admins)
  GET /api/brokers/status        股票 page 券商登录: which brokers can be logged in to again (admin mode)
  POST /api/brokers/login, /api/brokers/robinhood/finish, /api/brokers/wake   start, finish (admin mode)
  GET /api/brokers/robinhood/callback, /api/brokers/snaptrade/return   a broker's return -> /stocks
  GET /<anything else>           the React app (web/dist); unknown paths get index.html

Auth: the dashboard sits behind Authentik's proxy, which adds X-Authentik-Username to every request
it lets through. A NetworkPolicy only admits traffic from Authentik, so the header cannot be forged
from inside the cluster. DEV_NO_AUTH=1 skips the check for local development.

Topics are only loaded while someone is subscribed (or a snapshot is asked for), each on its own
interval; a topic is pushed only when its JSON changed. Python standard library, plus py_webauthn for passkeys.
"""
import base64
import concurrent.futures
import hashlib
import hmac
import http.client
import http.server
import json
import mimetypes
import os
import queue
import re
import socketserver
import ssl
import threading
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request

import brokers
import cards
import contrib
import infra
import integrations
import manju
import passkeys
import repos
import power
import resources
import sources
import stocks
import filehub  # blocked(): the credential-path rule, shared with the file service

FILEHUB = os.environ.get("FILEHUB_URL", "http://filehub.dashboard.svc:8090")
FILES_GROUP = os.environ.get("FILES_GROUP", "homelab-admins")
ADMIN_TOPICS = {"cards", "stocks", "code_admin", "codesum_admin", "contrib_admin"}  # financial data: streamed only in admin mode (finance_ok)
# Served without login (Authentik's skip_path_regex lists the same paths): they hold no data. The browser
# fetches them without the session cookie (manifest, its icons) or mid-login (service-worker update check);
# behind the outpost each such request gets a new session cookie, which broke logins in progress (sw.js
# explains). The icons: iOS's Add to Home Screen and the manifest's install fetch them, often before or
# without a login, and a login page in their place leaves a blank Home Screen icon. Exact paths only (the
# raw request path is compared as is: no prefix, no decoding), so nothing else becomes public.
PUBLIC_FILES = {"/sw.js", "/manifest.webmanifest", "/apple-touch-icon.png", "/favicon.svg", "/icon-192.png", "/icon-512.png"}
GROUP_TOPICS = {"manju"}  # personal, not financial: FILES_GROUP members only, no admin password

# Admin mode. Financial pages (信用卡, 股票, Financial Brain/quant) are hidden until an admin (FILES_GROUP)
# unlocks them with ADMIN_PASSWORD; no username, the Authentik login already says who it is. The
# unlock is an HMAC-signed cookie (ADMIN_SESSION_KEY, shared by both replicas) that lasts ADMIN_TTL.
# A passkey (passkeys.py) gives the same cookie without typing; adding one takes the password.
# ADMIN_GATE=off turns the password step off: admins see the financial pages at once, as before.
# Both values come from Secret dashboard/admin-gate (homelab scripts/dashboard_secrets.py); the gate
# switch from ConfigMap dashboard/admin-gate (scripts/admin-gate.sh on|off).
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
# No per-process fallback key: with two replicas it would unlock on one pod only. Missing key = locked.
ADMIN_SESSION_KEY = os.environ.get("ADMIN_SESSION_KEY", "").encode()
ADMIN_GATE = os.environ.get("ADMIN_GATE", "on").strip().lower() not in ("off", "0", "false", "no")
_TTL = os.environ.get("ADMIN_TTL", "")
ADMIN_TTL = int(_TTL) if _TTL.isascii() and _TTL.isdigit() and int(_TTL) >= 60 else 12 * 3600  # a bad value must not crash-loop
ADMIN_RECHECK = 300  # a stream carrying financial topics ends this often, so a lock elsewhere takes effect
ADMIN_COOKIE = "hl_admin"
ADMIN_TRIES = 5  # wrong passwords allowed per user per ADMIN_TRY_WINDOW seconds
ADMIN_TRY_WINDOW = 300
_ADMIN_FAILS = {}  # username -> times of recent wrong passwords
_ADMIN_LOCK = threading.Lock()


def admin_token(username, exp):
    msg = f"{username}|{exp}".encode()
    sig = hmac.new(ADMIN_SESSION_KEY, msg, hashlib.sha256).digest()
    return f"{exp}.{base64.urlsafe_b64encode(sig).decode().rstrip('=')}"


def passkey_seal(*parts):
    """MAC for what the passkey store keeps (passkeys.py). It covers the admin password too: change the
    password or the session key and every stored passkey and challenge is void."""
    message = json.dumps(["passkey", ADMIN_PASSWORD, *parts]).encode()
    return hmac.new(ADMIN_SESSION_KEY, message, hashlib.sha256).hexdigest()


def admin_until(username, cookie_header):
    """Expiry (unix time) of a valid admin cookie for this user, or 0."""
    if not ADMIN_SESSION_KEY:
        return 0
    for part in (cookie_header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name != ADMIN_COOKIE:
            continue
        exp = value.partition(".")[0]
        if not (exp.isascii() and exp.isdigit()):
            continue
        exp = int(exp)
        if time.time() < exp <= time.time() + ADMIN_TTL + 60 and \
                hmac.compare_digest(value.encode(), admin_token(username, exp).encode()):
            return exp
    return 0
OBSIDIAN_OPEN_URL = os.environ.get("OBSIDIAN_OPEN_URL", "http://obsidian.obsidian.svc:8765/open")
# The same helper reports whether the web Obsidian (Selkies on :3000, the compositor, the app) is up;
# the dashboard may reach nothing but :8765 in that pod (AuthorizationPolicy dashboard-only-open).
OBSIDIAN_HEALTH_URL = os.environ.get("OBSIDIAN_HEALTH_URL", "http://obsidian.obsidian.svc:8765/healthz")

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.environ.get("STATIC_DIR", os.path.join(HERE, "..", "web", "dist"))
APPS_FILE = os.environ.get("APPS_FILE", os.path.join(HERE, "apps.json"))
DEV_NO_AUTH = os.environ.get("DEV_NO_AUTH") == "1"
HEARTBEAT = 20
# Agent system hub (homelab develop.md 24); its API key comes from Secret dashboard/agents-hub.
AGENTS_URL = os.environ.get("AGENTS_URL", "http://hub.agents.svc:8080")
AGENTS_TOKEN = os.environ.get("AGENTS_TOKEN", "")
DOCTOR_DECIDE_RE = re.compile(r"/api/doctor/approvals/([0-9]{1,9})/(approve|reject)")
# Agent context index (homelab develop.md 30): the AI page's 上下文 card manages it through this proxy.
CONTEXT_URL = os.environ.get("CONTEXT_URL", "http://api.context.svc:8080")
CONTEXT_TOKEN = os.environ.get("CONTEXT_TOKEN", "")
CONTEXT_GET_RE = re.compile(r"/api/context/(items|items/[0-9]{1,12}|search|stats)")
CONTEXT_POST_RE = re.compile(r"/api/context/(items/[0-9]{1,12}/ops|ops/[0-9]{1,12}/cancel)")
CONTEXT_QUERY_KEYS = {"kind", "host", "q", "k"}
# media-src blob: is for the 文件 page's transcoded videos: hls.js feeds the <video> through Media
# Source Extensions, whose object URL is a blob:. Nothing else on the page creates media blobs.
# frame-src 'self': the 文件 page's fallback PDF viewer (an iframe of /api/files/file, when pdf.js cannot open a
# file). Nothing else is framed: the reader panel renders notes, text and PDFs itself (it framed the web
# Obsidian until 2026-11-07, which Authentik's login page, X-Frame-Options DENY, refused). pdf.js runs its
# worker from a same-origin build asset (/assets/pdf.worker.min-*.mjs) and fetches its CMaps and fonts from
# /pdfjs/<version>/, so script-src and connect-src stay 'self' (no blob: worker).
CSP = ("default-src 'self'; img-src 'self' data:; media-src 'self' blob:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-src 'self'; "
       "font-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


# ---------------------------------------------------------------- apps and their health

def apps_catalogue():
    with open(APPS_FILE, encoding="utf8") as f:
        return json.load(f)


# Internal health URLs use self-signed certificates (TrueNAS, PBS), so the check does not verify TLS.
# It only asks "does something answer"; no credentials are ever sent.
_INSECURE = ssl.create_default_context()
_INSECURE.check_hostname = False
_INSECURE.verify_mode = ssl.CERT_NONE
_HISTORY = {}  # app id -> last 30 latencies in ms (None = down), for sparklines
_HISTORY_LOCK = threading.Lock()


def ping(url):
    """Any HTTP answer below 500 counts as up (a login page or 401 still means the service runs)."""
    start = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": "homelab-dashboard-health"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=6, context=_INSECURE) as r:
            code = r.status
    except urllib.error.HTTPError as err:
        code = err.code
    except (urllib.error.URLError, OSError, ValueError):
        return {"up": False, "ms": None, "code": None}
    ms = round((time.monotonic() - start) * 1000)
    return {"up": code < 500, "ms": ms, "code": code}


def load_apps():
    cat = apps_catalogue()
    checks = {a["id"]: a["ping"] for a in cat["apps"] if a.get("ping")}
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        results = dict(zip(checks, pool.map(ping, checks.values())))
    with _HISTORY_LOCK:
        for app_id, r in results.items():
            h = _HISTORY.setdefault(app_id, [])
            h.append(r["ms"] if r["up"] else None)
            del h[:-30]
        history = {k: list(v) for k, v in _HISTORY.items()}
    for a in cat["apps"]:
        r = results.get(a["id"])
        a["status"] = None if r is None else {**r, "history": history.get(a["id"], [])}
    up = sum(1 for r in results.values() if r["up"])
    cat.pop("_note", None)
    return {"ok": True, "at": int(time.time()), "checked": len(results), "up": up, **cat}


# ---------------------------------------------------------------- agent system proxy

def agents_call(method, path, user="dashboard", body=None):
    """Forward to the agents hub with the dashboard's token and the signed-in user. Returns (status, bytes, ctype)."""
    if not AGENTS_TOKEN:
        return 503, b'{"error":"agents not configured"}', "application/json"
    req = urllib.request.Request(AGENTS_URL + path, method=method, data=body,
                                 headers={"X-Agents-Token": AGENTS_TOKEN, "X-Agents-User": user,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            # Never pass the hub's content type through: reports are model-written, so anything that
            # is not JSON is served as plain text (no HTML under the dashboard's origin).
            up = (r.headers.get("Content-Type") or "").split(";")[0].strip()
            return r.status, r.read(), ("application/json" if up == "application/json" else "text/plain; charset=utf-8")
    except urllib.error.HTTPError as err:
        return err.code, err.read() or b"{}", "application/json"
    except (urllib.error.URLError, OSError):
        return 502, b'{"error":"agents hub unreachable"}', "application/json"


def context_call(method, path, body=None, timeout=30):
    """Forward to context-api's admin API. Callers are admins only (the index holds personal memories).
    Returns (status, bytes); the answer is always served as JSON."""
    if not CONTEXT_TOKEN:
        return 503, b'{"error":"context index not configured"}'
    req = urllib.request.Request(CONTEXT_URL + path, method=method, data=body,
                                 headers={"X-Ctx-Token": CONTEXT_TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as err:
        try:
            return err.code, err.read() or b"{}"
        except Exception:
            return err.code, b"{}"
    except Exception:  # URLError, OSError, IncompleteRead, ...: always an answer, never a dropped connection
        return 502, b'{"error":"context index unreachable"}'


def context_query(query):
    """Only the known query keys, re-encoded (nothing else reaches context-api)."""
    q = {k: v[-1][:500] for k, v in urllib.parse.parse_qs(query).items() if k in CONTEXT_QUERY_KEYS}
    return ("?" + urllib.parse.urlencode(q)) if q else ""


def load_agents():
    code, body, _ = agents_call("GET", "/api/snapshot")
    if code != 200:
        return {"ok": False, "error": json.loads(body or b"{}").get("error", f"HTTP {code}")}
    return json.loads(body)


# ---------------------------------------------------------------- videos the browser cannot decode

# The 文件 page plays a video natively when it can. When the browser cannot decode it (MPEG-4 Part 2,
# HEVC in Chrome, ...) and it lives on storage nas-media, Jellyfin on media01 (NVENC) transcodes it
# to H.264 HLS. The browser never talks to Jellyfin (CSP media-src 'self', and the API key stays
# here): it gets the item id from /api/media/item and then fetches the playlists and segments
# through /api/media/hls/<id>/..., which only reaches Jellyfin's HLS paths of that one item.
MEDIA_STORAGE = "nas-media"
MEDIA_ROOT = "/media/"  # the Jellyfin container mounts TrueNAS tank/media (storage nas-media's root) here
MEDIA_ITEM_RE = re.compile(r"[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# Everything Jellyfin's dynamic HLS answers with, relative to /Videos/<id>/: the master playlist, the
# variant playlist, and segments (hls1/<playlist>/<n>.ts, or .mp4 with -1.mp4 as the fMP4 init part).
MEDIA_HLS_RE = re.compile(r"(?:master|main)\.m3u8|hls1/[A-Za-z0-9_]{1,32}/-?\d{1,7}\.(?:ts|mp4|m4s)")
MEDIA_SECRET_PARAMS = {"api_key", "apikey"}
MEDIA_URI_ATTR = re.compile(r'URI="([^"]*)"')
MEDIA_TYPES = {"m3u8": "application/vnd.apple.mpegurl", "ts": "video/mp2t", "mp4": "video/mp4", "m4s": "video/iso.segment"}


def jellyfin_get(path, timeout=20):
    """An authenticated GET to Jellyfin. The caller closes the response."""
    req = urllib.request.Request(integrations.URL["jellyfin"] + path,
                                 headers={"User-Agent": "homelab-dashboard", **integrations.jellyfin_auth()})
    return urllib.request.urlopen(req, timeout=timeout)


def jellyfin_json(path):
    with jellyfin_get(path) as r:
        return json.loads(r.read())


def media_lookup(p):
    """The Jellyfin item id of nas-media path p (no leading slash), or None. A name search first (one
    call); if Jellyfin's search misses it, walk down from the library folder that contains it."""
    want = MEDIA_ROOT + p
    stem = os.path.splitext(p.rsplit("/", 1)[-1])[0]
    q = urllib.parse.urlencode({"Recursive": "true", "IncludeItemTypes": "Movie,Video,Episode,MusicVideo",
                                "Fields": "Path", "searchTerm": stem, "Limit": "200"})
    for it in jellyfin_json("/Items?" + q).get("Items") or []:
        if it.get("Path") == want:
            return it["Id"]
    parent = None
    for lib in jellyfin_json("/Library/VirtualFolders") or []:
        for loc in lib.get("Locations") or []:
            if want.startswith(loc.rstrip("/") + "/"):
                parent = lib.get("ItemId")
    for _ in range(40):  # folder depth bound
        if not parent:
            return None
        q = urllib.parse.urlencode({"ParentId": parent, "Fields": "Path"})
        nxt = None
        for it in jellyfin_json("/Items?" + q).get("Items") or []:
            path = it.get("Path") or ""
            if path == want and not it.get("IsFolder"):
                return it["Id"]
            if it.get("IsFolder") and want.startswith(path.rstrip("/") + "/"):
                nxt = it["Id"]
        parent = nxt
    return None


def media_clean_query(query):
    """Drop any API key parameter (Jellyfin may put one in playlist URLs; the browser must never see it,
    and the proxy authenticates with the header instead)."""
    pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
    return urllib.parse.urlencode([(k, v) for k, v in pairs if k.lower() not in MEDIA_SECRET_PARAMS])


def media_rel(uri, item):
    """A URI from a Jellyfin playlist as a URL relative to /api/media/hls/<item>/ (which mirrors
    /Videos/<item>/), or None if it points anywhere but that item's HLS paths."""
    u = urllib.parse.urlsplit(uri)
    path = urllib.parse.unquote(u.path)
    if path.startswith("/"):
        base = f"/videos/{item}/"
        if not path.lower().startswith(base):
            return None
        path = path[len(base):]
    if not MEDIA_HLS_RE.fullmatch(path):
        return None
    q = media_clean_query(u.query)
    return path + ("?" + q if q else "")


def media_rewrite(text, item):
    """Point every URI in a playlist back through the proxy. Raises ValueError on a URI outside it."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            def attr(m):
                r = media_rel(m.group(1), item)
                if r is None:
                    raise ValueError(m.group(1))
                return f'URI="{r}"'
            out.append(MEDIA_URI_ATTR.sub(attr, line))
        elif s:
            r = media_rel(s, item)
            if r is None:
                raise ValueError(s)
            out.append(r)
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def media_master_query(item):
    """Jellyfin decides what to transcode from these; H.264 + AAC plays in every browser. A fresh device
    and play session per playback, so two viewers never share (or kill) one transcode."""
    session = uuid.uuid4().hex
    return urllib.parse.urlencode({
        "MediaSourceId": item, "DeviceId": "homelab-dashboard-" + session[:12], "PlaySessionId": session,
        "VideoCodec": "h264", "AudioCodec": "aac", "SegmentContainer": "ts", "TranscodingMaxAudioChannels": "2",
        "MaxStreamingBitrate": "20000000", "VideoBitrate": "8000000", "AudioBitrate": "192000",
        "BreakOnNonKeyFrames": "true"})


# ---------------------------------------------------------------- 代码 page

_CODE_LOCK = threading.Lock()  # one load at a time: code and codesum expire together


def load_code():
    with _CODE_LOCK:  # the second caller waits and then gets the fresh cache entry
        return sources.CACHE.get("code", 45, lambda: repos.load_code(sources, load_agents))


def load_codesum(admin=False):
    code = load_code() if admin else repos.without_finance(load_code())
    if not code.get("ok"):
        return {"ok": False, "error": code.get("error", "code unavailable")}
    return {"ok": True, "at": code["at"], "stale": code.get("stale", False), **repos.summary(code)}


def load_contrib(admin=False):
    body = sources.CACHE.get("contrib", 600, contrib.load_contrib)
    if admin:
        return {k: v for k, v in body.items() if k != "hours_public"}
    return {k: v for k, v in contrib.without_finance(body).items() if k != "hours_public"}


# ---------------------------------------------------------------- topics and the push hub

# name -> (seconds between loads while subscribed, loader). Loaders in sources.py cache upstream
# answers themselves, so a short interval here never multiplies calls to slow upstreams.
TOPICS = {
    "apps": (30, load_apps),
    "me": (60, sources.VIEWS["me"]),
    "geo": (300, sources.VIEWS["geo"]),
    "cluster": (15, sources.VIEWS["cluster"]),
    "cicd": (30, sources.VIEWS["cicd"]),
    "radar": (3600, sources.VIEWS["radar"]),
    "stars": (300, sources.VIEWS["stars"]),
    "ai": (60, sources.VIEWS["ai"]),
    # Which agent sessions are mid-task on each machine (pve01 polls them every minute).
    "ailive": (15, sources.VIEWS["ailive"]),
    # 资源 page (resources.py): every machine's CPU, memory, disk, network and GPU.
    # 信用卡 page (cards.py): this month's card benefits from Financial Brain.
    "cards": (60, lambda: sources.CACHE.get("cards", 60, cards.load_cards)),
    # 股票 page (stocks.py): the Financial Brain stock portfolio with quotes, read only (four upstream GETs),
    # fetched every stocks.EVERY (5 min). The 15 s interval only checks the cache, so a fetch is at most 15 s late.
    "stocks": (15, lambda: sources.CACHE.get("stocks", stocks.EVERY, stocks.load_stocks)),
    "resources": (20, lambda: sources.CACHE.get("resources", 15, resources.load_resources)),
    # 资源 page 电量 card (power.py): modelled watts per machine, kWh by day, saving tips. History cached 10 min.
    "power": (60, lambda: sources.CACHE.get("power", 50, power.load_power)),
    # Key information from inside each app, for the launcher's info cards (integrations.py).
    "appinfo": (60, lambda: {"ok": True, "at": int(time.time()), **integrations.load_appinfo()}),
    # 基础设施 page (infra.py): Proxmox + PBS, TrueNAS, Kubernetes storage, disk/DNS/uptime health.
    "pve": (30, infra.load_pve),
    "nas": (30, infra.load_nas),
    "storage": (60, infra.load_storage),
    "health": (60, infra.load_health),
    # Agents page: tasks, their states and the Router's messages (homelab develop.md 24).
    "agents": (3, load_agents),
    # 代码 page (repos.py): every deploying repository's commits through 提交 → … → 运行, read only.
    # codesum is the home page's one-line summary of the same data (code is ~100 kB, codesum ~1 kB).
    # Without the finance repositories (repos.FINANCE_REPOS); the *_admin twins include them, admin mode only.
    "code": (30, lambda: repos.without_finance(load_code())),
    "codesum": (30, lambda: load_codesum()),
    "code_admin": (30, lambda: load_code()),
    "codesum_admin": (30, lambda: load_codesum(admin=True)),
    # Ambient contribution graph (contrib.py): commits per day over the last year, all deploying repositories.
    "contrib": (120, lambda: load_contrib()),
    "contrib_admin": (120, lambda: load_contrib(admin=True)),
    # AI 漫剧 page (manju.py): the production status orca02's collector writes every 15 s, data only.
    "manju": (10, lambda: sources.CACHE.get("manju", 8, manju.load_manju)),
}


class Hub:
    def __init__(self):
        self.lock = threading.Lock()
        self.subs = {}      # queue -> set of topics
        self.snap = {}      # topic -> (sha, json bytes)
        self.due = {}       # topic -> next load time
        self.loading = set()
        threading.Thread(target=self._loop, daemon=True).start()

    def subscribe(self, topics):
        q = queue.Queue(maxsize=64)
        with self.lock:
            self.subs[q] = set(topics)
            for t in topics:
                self.due.setdefault(t, 0)
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subs.pop(q, None)

    def poke(self, topic):
        """Reload a topic on the next loop tick (after a write that changes it)."""
        with self.lock:
            if topic in self.due:
                self.due[topic] = 0

    def snapshot(self, topic, wait=True):
        """Current JSON bytes of a topic; loads it now if it has never been loaded."""
        with self.lock:
            hit = self.snap.get(topic)
        if hit or not wait:
            return hit[1] if hit else None
        self._load(topic)
        with self.lock:
            return self.snap.get(topic, (None, None))[1]

    def _wanted(self):
        with self.lock:
            return set().union(*self.subs.values()) if self.subs else set()

    def _loop(self):
        while True:
            now = time.time()
            for t in self._wanted():
                with self.lock:
                    if self.due.get(t, 0) > now or t in self.loading:
                        continue
                    self.loading.add(t)
                    self.due[t] = now + TOPICS[t][0]
                threading.Thread(target=self._load, args=(t, True), daemon=True).start()
            time.sleep(1)

    def _load(self, topic, from_loop=False):
        try:
            data = TOPICS[topic][1]()
        except Exception as err:  # a broken source must not take the stream down
            data = {"ok": False, "error": f"{topic} unavailable: {type(err).__name__}"}
        finally:
            if from_loop:
                with self.lock:
                    self.loading.discard(topic)
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        sha = hashlib.sha256(body).hexdigest()
        with self.lock:
            old = self.snap.get(topic)
            if old and old[0] == sha:
                return
            self.snap[topic] = (sha, body)
            targets = [q for q, ts in self.subs.items() if topic in ts]
        for q in targets:
            try:
                q.put_nowait((topic, body))
            except queue.Full:  # a stalled client: drop the update, it gets the next one
                pass


HUB = Hub()
STOCKS_SETTLE = 20  # seconds for broker-sync to sync a broker after a login and report it


def refresh_stocks_soon():
    """After a broker login: reload the stocks topic once broker-sync has had time to report."""
    def refresh():
        sources.CACHE.forget("stocks")
        HUB.poke("stocks")
    t = threading.Timer(STOCKS_SETTLE, refresh)
    t.daemon = True
    t.start()


# ---------------------------------------------------------------- HTTP

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "homelab-dashboard"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def headers_common(self, ctype, cache, length=None):
        self.send_header("Content-Type", ctype)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")

    def send(self, code, body, ctype="application/json", cache="no-store", etag=None, cookies=()):
        self.send_response(code)
        for c in cookies:
            self.send_header("Set-Cookie", c)
        if self.close_connection:
            # Tell the proxy, so it does not put this connection back in its pool and send the
            # next request into a socket we are about to close.
            self.send_header("Connection", "close")
        if etag:
            self.send_header("ETag", etag)
        self.headers_common(ctype, cache, len(body))
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, location):
        """303 to a path on this site (the broker login returns land here)."""
        self.send_response(303)
        self.send_header("Location", location)
        self.headers_common("text/plain; charset=utf-8", "no-store", 0)
        self.end_headers()

    def user(self):
        name = self.headers.get("X-Authentik-Username")
        if name:
            return {"username": name, "name": self.headers.get("X-Authentik-Name") or name}
        return {"username": "dev", "name": "Dev"} if DEV_NO_AUTH else None

    def body_guard(self, method):
        """Close the connection whenever a request body might be left unread.

        The handler keeps connections alive (HTTP/1.1), and do_GET and the early returns in do_POST
        never read the body. Unread body bytes would then be parsed as the next request on the same
        connection, with headers of the sender's choosing (such as X-Authentik-Username), behind
        Authentik's back. So: no chunked bodies at all, GET with a body closes, and POST always
        closes (it is rare: dispatching an agent task)."""
        if "Transfer-Encoding" in self.headers:
            self.close_connection = True
            self.send(400, b'{"error":"transfer-encoding not supported"}')
            return False
        # Keep-alive only for a GET whose body is certainly empty: no Content-Length, or exactly one
        # that is 0. Anything else (two lengths, a non-zero one, any POST) closes afterwards.
        lengths = self.headers.get_all("Content-Length") or []
        if method == "POST" or len(lengths) > 1 or (lengths and lengths[0].strip() != "0"):
            self.close_connection = True
        return True

    def do_GET(self):
        if not self.body_guard("GET"):
            return
        path, _, query = self.path.partition("?")
        if path == "/healthz":
            return self.send(200, b"ok", "text/plain")
        if path in PUBLIC_FILES:
            return self.static(path)
        user = self.user()
        if user is None:
            return self.send(401, b'{"error":"unauthorized"}')
        if path == "/api/whoami":
            return self.send(200, json.dumps(user, ensure_ascii=False).encode())
        if path == "/api/admin":
            return self.send(200, json.dumps(self.admin_state()).encode())
        if path.startswith("/api/topic/"):
            topic = path[len("/api/topic/"):]
            if topic not in TOPICS or (topic in ADMIN_TOPICS and not self.finance_ok()) or \
                    (topic in GROUP_TOPICS and not self.is_admin()):
                return self.send(404, b'{"error":"unknown topic"}')
            return self.send(200, HUB.snapshot(topic) or b'{"ok":false}')
        if path == "/api/stream":
            return self.stream(urllib.parse.parse_qs(query).get("topics", [""])[0])
        if path.startswith("/api/files/"):
            return self.files_proxy(path[len("/api/files"):], query, user)
        if path == "/api/obsidian/health":
            if not self.files_admin():
                return
            return self.obsidian_health()
        if path.startswith("/api/cards/month/"):
            if not self.finance_admin():  # personal financial data: admin mode only
                return
            m = path[len("/api/cards/month/"):]
            if not cards.MONTH_RE.fullmatch(m):
                return self.send(400, b'{"error":"bad month"}')
            got = sources.CACHE.get("cards:" + m, 60, lambda: cards.load_month(m))
            return self.send(200 if got.get("ok") else 502, json.dumps(got, ensure_ascii=False).encode())
        if path == "/api/cards/spend-advice":  # 消费建议: the monthly advice report (admin mode)
            if not self.finance_admin():
                return
            code, out = cards.load_spend_advice()
            return self.send(code, json.dumps(out, ensure_ascii=False).encode())
        if path == "/api/cards/spend-alerts":  # 消费提醒: summary + the top open alerts (admin mode)
            if not self.finance_admin():
                return
            code, out = cards.load_spend_alerts()
            return self.send(code, json.dumps(out, ensure_ascii=False).encode())
        if path.startswith("/api/host/"):
            name = urllib.parse.unquote(path[len("/api/host/"):])
            if name not in resources.MACHINES:
                return self.send(404, b'{"error":"unknown machine"}')
            got = sources.CACHE.get("host:" + name, 30, lambda: resources.load_host(name))
            return self.send(200 if got.get("ok") else 502, json.dumps(got, ensure_ascii=False).encode())
        if path == "/api/media/item":
            return self.media_item(query)
        if path.startswith("/api/media/hls/"):
            return self.media_hls(path[len("/api/media/hls/"):], query)
        if CONTEXT_GET_RE.fullmatch(path):
            if not self.context_admin():
                return
            code, body = context_call("GET", "/api/admin/" + path[len("/api/context/"):] + context_query(query))
            return self.send(code, body)
        if path == "/api/brokers/status":  # 股票 page: which brokers can be logged in to again (admin mode)
            if not self.finance_admin():
                return
            code, out = brokers.status()
            return self.send(code, json.dumps(out, ensure_ascii=False).encode())
        # A broker's return: the admin cookie (SameSite=Strict) does not come with a cross-site
        # redirect, so these only pass the outcome on to the 股票 page, which finishes with a POST.
        if path == "/api/brokers/robinhood/callback":  # after Robinhood's login
            return self.redirect(brokers.robinhood_return(query))
        if path == "/api/brokers/snaptrade/return":  # after SnapTrade's connection portal
            return self.redirect(brokers.back("snaptrade", brokers.snaptrade_result(query)))
        if path == "/api/doctor":  # 基础设施 → 巡检: the homelab doctor's incidents and approvals (agents hub)
            if not self.doctor_admin():
                return
            code, body, _ = agents_call("GET", "/api/doctor", user["username"])
            return self.send(code, body)  # always JSON: the hub's answer is never served as anything else
        if path.startswith("/api/agents/tasks/"):
            rest = path[len("/api/agents/tasks/"):].split("/")
            if rest[0].isascii() and rest[0].isdigit() and rest[1:] in ([], ["report"]):
                code, body, ctype = agents_call("GET", "/api/tasks/" + "/".join(rest), user["username"])
                return self.send(code, body, ctype)
        if path.startswith("/api/"):
            return self.send(404, b'{"error":"not found"}')
        return self.static(path)

    def is_admin(self):
        groups = [g.strip() for g in (self.headers.get("X-Authentik-Groups") or "").split("|")]
        return DEV_NO_AUTH or FILES_GROUP in groups

    def finance_until(self):
        """Admin mode: until when this request may see financial data (0 = not at all)."""
        if not self.is_admin():
            return 0
        if not ADMIN_GATE or DEV_NO_AUTH:
            return float("inf")
        return admin_until((self.user() or {}).get("username", ""), self.headers.get("Cookie"))

    def finance_ok(self):
        return self.finance_until() > 0

    def finance_admin(self):
        """Like files_admin, for the financial pages: sends the 403 itself unless in admin mode."""
        if self.finance_ok():
            return True
        self.send(403, '{"ok":false,"error":"需要先进入管理员模式","admin":true}'.encode())
        return False

    def admin_state(self):
        until = self.finance_until()
        return {"gate": ADMIN_GATE, "eligible": self.is_admin(), "unlocked": until > 0,
                "until": None if until in (0, float("inf")) else int(until),
                "configured": bool(ADMIN_PASSWORD and ADMIN_SESSION_KEY) or not ADMIN_GATE}

    def admin_cookie(self, value, max_age):
        return (f"{ADMIN_COOKIE}={value}; Path=/api; Max-Age={max_age}; HttpOnly; Secure; "
                "SameSite=Strict")

    def admin_ready(self):
        """May this request try to unlock admin mode? Sends the refusal itself when not."""
        if not self.is_admin():
            self.send(403, '{"ok":false,"error":"只有管理员可以进入管理员模式"}'.encode())
        elif not (ADMIN_PASSWORD and ADMIN_SESSION_KEY):
            self.send(503, '{"ok":false,"error":"管理员密码还没配置"}'.encode())
        else:
            return True
        return False

    def password_ok(self, name, pw):
        """Check the admin password, counting wrong ones. Sends the refusal itself when not right."""
        if not isinstance(pw, str):
            self.send(400, b'{"ok":false,"error":"bad body"}')
            return False
        now = time.time()
        # Book the attempt as a failure before comparing, inside the lock, so parallel requests
        # cannot all pass the check at once; a right password removes it again.
        with _ADMIN_LOCK:
            fails = [t for t in _ADMIN_FAILS.get(name, []) if now - t < ADMIN_TRY_WINDOW]
            limited = len(fails) >= ADMIN_TRIES
            _ADMIN_FAILS[name] = fails if limited else fails + [now]
        if limited:
            self.send(429, '{"ok":false,"error":"密码错太多次，过几分钟再试"}'.encode())
            return False
        # Compare digests, so the time taken says nothing about the password's length.
        if not hmac.compare_digest(hashlib.sha256(pw.encode(errors="surrogatepass")).digest(),
                                   hashlib.sha256(ADMIN_PASSWORD.encode()).digest()):
            self.send(401, '{"ok":false,"error":"密码不对"}'.encode())
            return False
        with _ADMIN_LOCK:
            _ADMIN_FAILS.pop(name, None)
        return True

    def send_unlocked(self, name):
        exp = int(time.time()) + ADMIN_TTL
        out = {"ok": True, "gate": True, "eligible": True, "unlocked": True, "until": exp, "configured": True}
        return self.send(200, json.dumps(out).encode(),
                         cookies=[self.admin_cookie(admin_token(name, exp), ADMIN_TTL)])

    def admin_unlock(self, user, body):
        if self.is_admin() and not ADMIN_GATE:
            return self.send(200, json.dumps({"ok": True, **self.admin_state()}).encode())
        if not self.admin_ready():
            return
        try:
            pw = json.loads(body or b"{}").get("password")
        except (ValueError, AttributeError):
            pw = None
        if self.password_ok(user["username"], pw):
            return self.send_unlocked(user["username"])

    def admin_passkey(self, step, user, body):
        if not ADMIN_GATE:  # nothing to unlock
            return self.send(503, '{"ok":false,"error":"管理员模式没有开启密码"}'.encode())
        if not self.admin_ready():
            return
        if len(body) > 16_000:  # a credential is a few KB
            return self.send(413, b'{"ok":false,"error":"bad length"}')
        try:
            data = json.loads(body or b"{}")
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            return self.send(400, b'{"ok":false,"error":"bad body"}')
        name = user["username"]
        try:
            if step == "options":
                options = passkeys.login_options(passkey_seal, name)
                return self.send(200, json.dumps({"ok": True, "options": options}).encode())
            if step == "unlock":
                if passkeys.check_login(passkey_seal, name, data.get("credential")):
                    print(f"admin mode: {name!r} unlocked with a passkey", flush=True)
                    return self.send_unlocked(name)
                return self.send(401, '{"ok":false,"error":"passkey 验证没通过"}'.encode())
            if step == "register-options":
                if not self.password_ok(name, data.get("password")):
                    return
                options = passkeys.register_options(passkey_seal, name)
                return self.send(200, json.dumps({"ok": True, "options": options}).encode())
            if step == "register":
                if self.finance_until() <= 0:  # the password was just checked, and unlocked this browser
                    return self.send(401, '{"ok":false,"error":"需要先输入管理员密码"}'.encode())
                if passkeys.register(passkey_seal, name, data.get("credential")):
                    print(f"admin mode: passkey added for {name!r}", flush=True)
                    return self.send(200, b'{"ok":true}')
                return self.send(400, '{"ok":false,"error":"passkey 没有添加成功"}'.encode())
        except passkeys.Unavailable as e:
            print(f"admin mode: passkeys unavailable: {e}", flush=True)
            return self.send(503, '{"ok":false,"error":"passkey 暂时用不了，请用密码"}'.encode())
        return self.send(404, b'{"error":"not found"}')

    def files_admin(self):
        """Every machine's home directory is behind the 文件 page: admins only, not just any Authentik
        login. Sends the 403 itself and returns False when the user is not one."""
        groups = [g.strip() for g in (self.headers.get("X-Authentik-Groups") or "").split("|")]
        if not DEV_NO_AUTH and FILES_GROUP not in groups:
            self.send(403, b'{"ok":false,"error":"\u53ea\u6709\u7ba1\u7406\u5458\u53ef\u4ee5\u4f7f\u7528\u6587\u4ef6\u9875"}')
            return False
        return True

    def context_admin(self):
        """The context index holds every host's memories and instructions: admins only."""
        if self.is_admin():
            return True
        self.send(403, '{"ok":false,"error":"只有管理员可以管理 agent 上下文"}'.encode())
        return False

    def doctor_admin(self):
        """The homelab doctor shows cluster internals and can approve actions on it: admins only."""
        if self.is_admin():
            return True
        self.send(403, '{"ok":false,"error":"只有管理员可以查看巡检"}'.encode())
        return False

    def files_proxy(self, sub, query, user):
        """文件 page: pass a GET through to filehub (same pod network, never exposed itself). Streams the
        body so large downloads, video seeking (Range) and the job event stream work without buffering."""
        if sub not in ("/storages", "/list", "/file", "/jobs", "/audit", "/events", "/search", "/space", "/index", "/zip"):
            return self.send(404, b'{"error":"not found"}')
        if not self.files_admin():
            return
        headers = {"X-Filehub-User": user.get("username") or "?"}
        if self.headers.get("Range"):
            headers["Range"] = self.headers["Range"]
        req = urllib.request.Request(FILEHUB + sub + ("?" + query if query else ""), headers=headers)
        try:
            # /zip: filehub may list several folders afresh (SFTP) before the next bytes; Envoy's own idle
            # timeout is 5 minutes.
            up = urllib.request.urlopen(req, timeout=300 if sub == "/zip" else 60)
        except urllib.error.HTTPError as e:
            up = e
        except OSError:
            return self.send(502, b'{"ok":false,"error":"filehub unavailable"}')
        with up:
            self.send_response(up.status if hasattr(up, "status") else up.code)
            for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Content-Disposition",
                      "Content-Security-Policy", "X-Content-Type-Options", "Cache-Control", "ETag",  # ETag: the note editor's if_match
                      "X-Write-Blocked"):  # a skill folder or an auto-start path: the reader offers no 编辑
                if up.headers.get(h):
                    self.send_header(h, up.headers[h])
            # A batch download (/zip) is chunked without a length; pass the chunks on, and only end the body
            # properly when filehub did, so a zip cut short fails in the browser instead of looking complete.
            chunked = sub == "/zip" and not up.headers.get("Content-Length")
            if chunked:
                self.send_header("Transfer-Encoding", "chunked")
                self.close_connection = True
            elif not up.headers.get("Content-Length"):  # HTTP/1.1 keep-alive needs a length; else end with the body
                self.send_header("Connection", "close")
                self.close_connection = True
            if sub == "/events":
                self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            read = getattr(up, "read1", up.read)  # read1: pass on what has arrived (events) without waiting for more
            try:
                while True:
                    buf = read(256 * 1024)
                    if not buf:
                        break
                    self.wfile.write(b"%x\r\n" % len(buf) + buf + b"\r\n" if chunked else buf)
                    if sub == "/events":
                        self.wfile.flush()
                if chunked:
                    self.wfile.write(b"0\r\n\r\n")
            except (OSError, http.client.HTTPException):  # the browser stopped (seek, closed preview), filehub
                self.close_connection = True                # stalled (timeout) or cut a chunked body short

    def media_item(self, query):
        if not self.files_admin():
            return
        qs = urllib.parse.parse_qs(query)
        s, p = qs.get("s", [""])[0], qs.get("p", [""])[0].strip("/")
        if s != MEDIA_STORAGE:
            return self.send(404, '{"ok":false,"error":"只有 media 存储里的视频能用 Jellyfin 转码"}'.encode())
        if not p or len(p) > 2048 or "\x00" in p or ".." in p.split("/"):
            return self.send(400, b'{"ok":false,"error":"bad path"}')
        if filehub.blocked(p):
            return self.send(403, '{"ok":false,"error":"这个路径受保护（凭据文件）"}'.encode())
        try:
            item = media_lookup(p)
        except integrations.Missing:
            return self.send(503, '{"ok":false,"error":"没有配置 Jellyfin"}'.encode())
        except (OSError, ValueError):  # unreachable, HTTP error or a non-JSON answer
            return self.send(502, '{"ok":false,"error":"连不上 Jellyfin"}'.encode())
        if not item:
            return self.send(404, '{"ok":false,"error":"Jellyfin 里没有这个视频（可能还没扫描）"}'.encode())
        return self.send(200, json.dumps({"ok": True, "id": item}).encode())

    def media_hls(self, rest, query):
        """Jellyfin's HLS for one item, under /api/media/hls/<id>/<sub>: playlists rewritten (no key, no
        URL outside this proxy), segments streamed. Only the HLS paths of /Videos/<id>/ are reachable."""
        if not self.files_admin():
            return
        item, _, sub = rest.partition("/")
        item = item.lower()
        if not MEDIA_ITEM_RE.fullmatch(item) or not MEDIA_HLS_RE.fullmatch(sub):
            return self.send(404, b'{"error":"not found"}')
        item = item.replace("-", "")
        q = media_master_query(item) if sub == "master.m3u8" else media_clean_query(query)
        try:
            # The first segment waits for the transcoder to start; later ones are usually ready.
            up = jellyfin_get(f"/Videos/{item}/{sub}?{q}", timeout=90)
        except integrations.Missing:
            return self.send(503, b'{"ok":false,"error":"jellyfin not configured"}')
        except urllib.error.HTTPError as e:
            e.close()
            return self.send(e.code if 400 <= e.code < 500 else 502, b'{"ok":false,"error":"jellyfin error"}')
        except OSError:
            return self.send(502, b'{"ok":false,"error":"jellyfin unavailable"}')
        with up:
            ext = sub.rsplit(".", 1)[-1]
            if ext == "m3u8":
                try:
                    body = media_rewrite(up.read(4 << 20).decode("utf-8"), item).encode()
                except (ValueError, UnicodeDecodeError, OSError):
                    return self.send(502, b'{"ok":false,"error":"unexpected playlist"}')
                return self.send(200, body, MEDIA_TYPES["m3u8"])
            self.send_response(200)
            self.headers_common(MEDIA_TYPES[ext], "no-store", up.headers.get("Content-Length"))
            if self.close_connection or not up.headers.get("Content-Length"):
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            try:
                while True:
                    buf = up.read(256 * 1024)
                    if not buf:
                        break
                    self.wfile.write(buf)
            except OSError:  # the player went away (seek, closed preview) or Jellyfin stalled
                self.close_connection = True

    FILES_WRITES = ("/mkdir", "/rename", "/trash", "/transfer", "/cancel", "/upload-check", "/zip")  # POSTs; /zip only plans

    def files_call(self, method, sub, query, user, body, length):
        """A write to filehub. `body` is bytes or a stream of `length` bytes (an upload); answers with
        filehub's JSON as is."""
        conn = http.client.HTTPConnection(urllib.parse.urlsplit(FILEHUB).hostname, urllib.parse.urlsplit(FILEHUB).port or 80,
                                          timeout=600)  # a big /transfer checks every item over SFTP first
        try:
            conn.putrequest(method, sub + ("?" + query if query else ""))
            conn.putheader("X-Filehub-User", user.get("username") or "?")
            conn.putheader("Content-Type", "application/json" if method == "POST" else "application/octet-stream")
            conn.putheader("Content-Length", str(length))
            conn.endheaders()
            left = 0
            try:
                if isinstance(body, bytes):
                    conn.send(body)
                else:
                    left = length
                    while left > 0:
                        try:
                            buf = body.read(min(256 * 1024, left))
                        except OSError:
                            buf = b""
                        if not buf:
                            # QA #6: the browser went away. Close filehub's connection now: it sees the body
                            # end, drops its temporary file and answers nobody (waiting here took up to 600 s).
                            self.close_connection = True
                            conn.close()
                            return None
                        left -= len(buf)  # read from the browser, whether or not filehub still takes it
                        conn.send(buf)
            except OSError:
                # filehub may answer early (refused upload) and close; its answer is still in the socket.
                self.close_connection = True
            r = conn.getresponse()
            out = r.read()
            # The rest of the browser's body, unread after an early answer: drop it (up to 64 MB) so the
            # browser gets the answer instead of a reset. The page asks /upload-check first, so this is rare.
            left = min(left, 64 << 20)
            while left > 0:
                buf = body.read(min(256 * 1024, left))
                if not buf:
                    break
                left -= len(buf)
            return self.send(r.status, out)
        except OSError:
            self.close_connection = True
            return self.send(502, b'{"ok":false,"error":"filehub unavailable"}')
        finally:
            conn.close()

    def do_PUT(self):
        """文件 page upload: the body streams through to filehub (no size limit here, nothing buffered)."""
        self.close_connection = True  # the body may be left unread on any early answer
        self.connection.settimeout(60)  # a browser that stalls for 60 s is treated as gone (QA: no idle timeout)
        path, _, query = self.path.partition("?")
        if "Transfer-Encoding" in self.headers:
            return self.send(400, b'{"error":"transfer-encoding not supported"}')
        user = self.user()
        if user is None:
            return self.send(401, b'{"error":"unauthorized"}')
        # Same-origin guard: a cross-site page cannot send this header without a CORS preflight we never allow.
        if self.headers.get("X-Requested-With") != "dashboard":
            return self.send(403, b'{"error":"forbidden"}')
        if path != "/api/files/upload":
            return self.send(404, b'{"error":"not found"}')
        if not self.files_admin():
            return
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not lengths[0].strip().isdigit():
            return self.send(411, b'{"error":"length required"}')
        return self.files_call("PUT", "/upload", query, user, self.rfile, int(lengths[0]))

    def obsidian_open(self, body):
        """The 文件 page opens a note of the Obsidian vault (storage nas-obsidian) in the web Obsidian:
        obsidian-open in the obsidian pod makes the running app switch to it (homelab develop.md
        19.8). Same admin check as file writes; credential paths are refused with filehub's own
        rule before anything is sent."""
        try:
            p = json.loads(body).get("p")
        except Exception:
            p = None
        if not isinstance(p, str) or not p.strip("/") or len(p) > 1024:
            return self.send(400, b'{"ok":false,"error":"bad path"}')
        p = p.strip("/")
        if filehub.blocked(p):
            return self.send(403, '{"ok":false,"error":"这个路径受保护（凭据文件）"}'.encode())
        req = urllib.request.Request(OBSIDIAN_OPEN_URL, data=json.dumps({"file": p}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return self.send(r.status, r.read())
        except urllib.error.HTTPError as e:
            return self.send(e.code, e.read()[:2000])
        except Exception:
            return self.send(502, '{"ok":false,"error":"连不上 Obsidian"}'.encode())

    def obsidian_health(self):
        """Whether the web Obsidian is up (the helper's own JSON: ok, web, selkies, display, app). The notes
        panel used it when it framed the web Obsidian; it renders notes itself since 2026-11-07, and this
        stays as a cheap diagnostic (curl /api/obsidian/health)."""
        try:
            with urllib.request.urlopen(OBSIDIAN_HEALTH_URL, timeout=5) as r:
                out = json.loads(r.read(4000))
        except Exception:
            return self.send(200, '{"ok":false,"error":"连不上 Obsidian"}'.encode())
        if not isinstance(out, dict):
            return self.send(200, b'{"ok":false,"error":"bad answer"}')
        keep = {k: out[k] is True for k in ("ok", "web", "selkies", "display", "app") if k in out}
        keep["ok"] = keep.get("ok", False) and all(keep.values())
        return self.send(200, json.dumps(keep).encode())

    def do_POST(self):
        if not self.body_guard("POST"):
            return
        path = self.path.partition("?")[0]
        user = self.user()
        if user is None:
            return self.send(401, b'{"error":"unauthorized"}')
        # Same-origin guard: a cross-site form cannot set this header or a JSON content type.
        if self.headers.get("X-Requested-With") != "dashboard" or \
                not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send(403, b'{"error":"forbidden"}')
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send(400, b'{"error":"bad length"}')
        limit = 300_000 if CONTEXT_POST_RE.fullmatch(path) else 64_000  # a whole skill or CLAUDE.md
        if not 0 <= n <= limit:
            return self.send(413 if n > 0 else 400, b'{"error":"bad length"}')
        body = self.rfile.read(n)
        if path == "/api/admin/unlock":
            return self.admin_unlock(user, body)
        if path.startswith("/api/admin/passkey/"):
            return self.admin_passkey(path[len("/api/admin/passkey/"):], user, body)
        if path == "/api/admin/lock":
            return self.send(200, b'{"ok":true}', cookies=[self.admin_cookie("", 0)])
        if path == "/api/cards/usage":  # 信用卡 page: record a benefit usage in Financial Brain (admin mode)
            if not self.finance_admin():
                return
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                return self.send(400, b'{"ok":false,"error":"bad body"}')
            code, out = cards.record_usage(payload)
            if out.get("ok"):
                HUB.poke("cards")
            return self.send(code, json.dumps(out, ensure_ascii=False).encode())
        if path in ("/api/brokers/login", "/api/brokers/robinhood/finish", "/api/brokers/wake"):  # 券商重新登录 (admin mode)
            if not self.finance_admin():
                return
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                return self.send(400, b'{"ok":false,"error":"bad body"}')
            if not isinstance(payload, dict):
                return self.send(400, b'{"ok":false,"error":"bad body"}')
            if path == "/api/brokers/login":
                code, out = brokers.start(payload)
            else:
                code, out = (brokers.finish(payload.get("callback")) if path.endswith("/finish")
                             else brokers.wake(payload.get("providers")))
                if code == 200:
                    refresh_stocks_soon()
            return self.send(code, json.dumps(out, ensure_ascii=False).encode())
        if path.startswith("/api/cards/spend-alerts/") and path.endswith("/status"):
            # 消费提醒: dismiss an alert or mark it not suspicious in Financial Brain (admin mode)
            if not self.finance_admin():
                return
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                return self.send(400, b'{"ok":false,"error":"bad body"}')
            alert_id = path[len("/api/cards/spend-alerts/"):-len("/status")]
            code, out = cards.set_spend_alert_status(alert_id, payload)
            return self.send(code, json.dumps(out, ensure_ascii=False).encode())
        if path == "/api/obsidian/open":
            if not self.files_admin():
                return
            return self.obsidian_open(body)
        if path == "/api/context/ask":
            # 问 skill: reads the index and asks a model, changes nothing, so the group is enough (no admin
            # mode). Only the question goes on; who asked comes from Authentik. The local model may take a while
            # and Haiku is the fallback after it, hence the long timeout.
            if not self.context_admin():
                return
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                return self.send(400, b'{"error":"bad body"}')
            q = payload.get("question") if isinstance(payload, dict) else None
            if not isinstance(q, str) or not 1 <= len(q.strip()) <= 2000:
                return self.send(400, '{"error":"问题要 1–2000 个字"}'.encode())
            code, out = context_call("POST", "/api/admin/ask", json.dumps({"question": q, "actor": user["username"]}).encode(),
                                     timeout=90)
            return self.send(code, out)
        if CONTEXT_POST_RE.fullmatch(path):
            # Editing CLAUDE.md, skills or agents changes the instructions of agents with shell access on
            # every host: writes need admin mode (the password gate), like the financial pages.
            if not self.context_admin() or not self.finance_admin():
                return
            sub = path[len("/api/context/"):]
            if sub.endswith("/cancel"):  # who cancelled is recorded in the op's result
                code, out = context_call("POST", "/api/admin/" + sub, json.dumps({"actor": user["username"]}).encode())
                return self.send(code, out)
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                return self.send(400, b'{"error":"bad body"}')
            if not isinstance(payload, dict):
                return self.send(400, b'{"error":"bad body"}')
            payload = {k: payload.get(k) for k in ("action", "content", "base_sha")}
            payload["actor"] = user["username"]  # who made the edit comes from Authentik, never the body
            code, out = context_call("POST", "/api/admin/" + sub, json.dumps(payload).encode())
            return self.send(code, out)
        if path.startswith("/api/files/") and path[len("/api/files"):] in self.FILES_WRITES:
            if not self.files_admin():
                return
            return self.files_call("POST", path[len("/api/files"):], "", user, body, len(body))
        m = DOCTOR_DECIDE_RE.fullmatch(path)
        if m:
            # 巡检: approve or reject one action the doctor proposed. A write on the cluster's behalf, so admin
            # mode as well (like the financial and context writes). The operator comes from Authentik, never
            # the body; only the action's hash passes on (the hub binds the approval to it).
            if not self.doctor_admin() or not self.finance_admin():
                return
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                return self.send(400, b'{"ok":false,"error":"bad body"}')
            h = payload.get("hash") if isinstance(payload, dict) else None
            if m.group(2) == "approve" and not (isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h)):
                return self.send(400, '{"ok":false,"error":"缺少动作的 hash"}'.encode())
            out = {"operator": user["username"]}
            if isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h):
                out["hash"] = h
            code, resp, _ = agents_call("POST", f"/api/doctor/approvals/{m.group(1)}/{m.group(2)}", user["username"],
                                        json.dumps(out).encode())
            return self.send(code, resp)
        target = None
        if path == "/api/agents/messages":
            target = "/api/messages"
        elif path.startswith("/api/agents/tasks/") and path.endswith("/messages"):
            tid = path[len("/api/agents/tasks/"):-len("/messages")]
            target = f"/api/tasks/{tid}/messages" if tid.isascii() and tid.isdigit() else None
        if not target:
            return self.send(404, b'{"error":"not found"}')
        code, out, ctype = agents_call("POST", target, user["username"], body)
        if code == 200:
            HUB.poke("agents")
        return self.send(code, out, ctype)

    def stream(self, raw):
        # Financial data (card benefits) only in admin mode; otherwise those topics are left out. A
        # stream carrying them ends when the admin cookie expires, and the browser reconnects.
        until = self.finance_until()
        topics = [t for t in raw.split(",") if t in TOPICS and (t not in ADMIN_TOPICS or until > 0)
                  and (t not in GROUP_TOPICS or self.is_admin())]
        if not any(t in ADMIN_TOPICS for t in topics):
            until = float("inf")
        elif ADMIN_GATE:  # re-present the cookie now and then: a lock (cookie cleared) in another tab then counts
            until = min(until, time.time() + ADMIN_RECHECK)
        if not topics:
            return self.send(400, b'{"error":"no known topics"}')
        self.send_response(200)
        self.headers_common("text/event-stream; charset=utf-8", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = HUB.subscribe(topics)
        try:
            self.wfile.write(b"retry: 3000\n\n")
            for t in topics:  # what is already known goes out at once
                body = HUB.snapshot(t, wait=False)
                if body:
                    self.event(t, body)
            self.wfile.flush()
            while time.time() < until:
                try:
                    t, body = q.get(timeout=HEARTBEAT)
                    self.event(t, body)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            HUB.unsubscribe(q)
            self.close_connection = True

    def event(self, topic, body):
        self.wfile.write(b"event: " + topic.encode() + b"\ndata: " + body + b"\n\n")

    def static(self, path):
        root = os.path.realpath(STATIC)
        rel = urllib.parse.unquote(path).lstrip("/") or "index.html"
        if "\x00" in rel:  # os.path raises on NUL; answer instead of dropping the connection
            return self.send(400, b"bad path", "text/plain")
        full = os.path.realpath(os.path.join(root, rel))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            if "." in os.path.basename(rel):  # a missing asset is a real 404
                return self.send(404, b"not found", "text/plain")
            full = os.path.join(root, "index.html")  # client-side route
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        # Hashed build assets never change. index.html must be revalidated on every load (it names
        # the current bundle); other public files (icons, globe textures) may be reused for a day
        # and then revalidated in the background.
        rel_full = os.path.relpath(full, root)
        if rel_full.startswith("assets" + os.sep):
            cache = "private, max-age=31536000, immutable"
        elif rel_full in ("index.html", "sw.js"):  # sw.js: the service-worker kill switch must arrive at once
            cache = "no-cache"
        else:
            cache = "private, max-age=86400, stale-while-revalidate=604800"
        # "private": these are served behind Authentik, so no shared cache (such as a CDN edge) may
        # keep them. A validator, so revalidation is a 304 with no body. Same image on every replica, so the
        # mtime and size agree across replicas.
        st = os.stat(full)
        etag = '"%x-%x"' % (st.st_mtime_ns, st.st_size)
        inm = self.headers.get("If-None-Match", "")
        tags = [t.strip().removeprefix("W/") for t in inm.split(",")]
        if etag in tags or "*" in tags:
            self.send_response(304)
            if self.close_connection:
                self.send_header("Connection", "close")
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache)
            self.end_headers()
            return
        with open(full, "rb") as f:
            return self.send(200, f.read(), ctype, cache, etag=etag)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64  # the default 5 resets connections when a page's requests arrive together


mimetypes.add_type("application/manifest+json", ".webmanifest")
# pdf.js's worker is a .mjs asset; a module worker is refused unless it is served as JavaScript, and the
# image's Python has no /etc/mime.types to fall back on.
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("font/woff2", ".woff2")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    if ADMIN_GATE and not (ADMIN_PASSWORD and ADMIN_SESSION_KEY):
        print("admin mode: ADMIN_PASSWORD or ADMIN_SESSION_KEY missing, financial pages stay locked", flush=True)
    print(f"homelab-dashboard on :{port} (static {os.path.realpath(STATIC)})", flush=True)
    threading.stack_size(16 << 20)  # the image's threads get 1 MiB: deeply nested JSON in a request must not overflow the C stack
    Server(("0.0.0.0", port), Handler).serve_forever()
