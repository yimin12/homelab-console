"""Key information from inside each app, for the launcher's info cards (topic "appinfo").

Every integration returns the same small shape, so the front end renders all of them with one
component:

  {"metrics": [{"label", "value", "unit"?, "tone"?}],   1-3, most important first
   "items":   [{"title", "sub"?, "right"?}],            0-3 rows
   "bar":     {"value": 0..1, "label"}?,                usage
   "spark":   [numbers]?,                               trend, <= 30 points
   "error":   str?}                                      set when the integration failed

Integrations are independent: each is cached on its own (sources.CACHE), they run concurrently
with short timeouts, and one failing only marks its own card. Credentials come from environment
variables (Secret dashboard/integrations, made by the homelab repo's scripts/dashboard_secrets.py)
and never appear in the output. Every call uses the in-cluster address, never the Authentik-
protected public hostname. Python standard library only.
"""
import base64
import concurrent.futures
import datetime as dt
import http.cookiejar
import json
import os
import socket
import ssl
import struct
import time
import urllib.error
import urllib.parse
import urllib.request

import sources

TIMEOUT = 8
_INSECURE = ssl.create_default_context()
_INSECURE.check_hostname = False
_INSECURE.verify_mode = ssl.CERT_NONE  # in-cluster appliances use self-signed certificates

URL = {
    "pve": os.environ.get("PVE_URL", "https://pve01.homelab-external.svc:8006"),
    "pbs": os.environ.get("PBS_URL", "https://pbs.homelab-external.svc:8007"),
    "truenas": os.environ.get("TRUENAS_HOST", "truenas.homelab-external.svc"),
    "jellyfin": os.environ.get("JELLYFIN_URL", "http://jellyfin.homelab-external.svc:8096"),
    "immich": "http://server.immich.svc:2283",
    "sonarr": "http://sonarr.homelab-external.svc:8989",
    "radarr": "http://radarr.homelab-external.svc:7878",
    "prowlarr": "http://prowlarr.homelab-external.svc:9696",
    "qbittorrent": "http://qbittorrent.homelab-external.svc:8080",
    "paperless": "http://web.paperless.svc:8000",
    "readeck": "http://readeck.tools.svc:8000",
    "freshrss": "http://freshrss.tools.svc",
    "changedetection": "http://changedetection.tools.svc:5000",
    "adguard-a": "http://adguard-a.dns.svc",
    "adguard-b": "http://adguard-b.dns.svc",
    "kuma": "http://kuma.homelab-external.svc:3001",
    "vault": "http://vault-active.vault.svc:8200",
    "glances": "http://glances.homelab-external.svc:61208",
    "scrutiny": "http://scrutiny.homelab-external.svc:8080",
    "syncthing": "http://syncthing.homelab-external.svc:20910",
    "argocd": os.environ.get("ARGOCD_URL", "http://argocd-server.argocd.svc"),
}


class Missing(Exception):
    """A credential is not configured."""


def env(name):
    v = os.environ.get(name)
    if not v:
        raise Missing(name)
    return v


def req(url, headers=None, data=None, method=None, raw=False, opener=None):
    r = urllib.request.Request(url, data=data, method=method,
                               headers={"User-Agent": "homelab-dashboard", "Accept": "application/json", **(headers or {})})
    if opener:
        resp = opener.open(r, timeout=TIMEOUT)
    else:
        resp = urllib.request.urlopen(r, timeout=TIMEOUT, context=_INSECURE if url.startswith("https") else None)
    with resp:
        body = resp.read()
        return (body, resp.headers) if raw else json.loads(body or b"null")


def basic(user, pw):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}


# ---------------------------------------------------------------- formatting

def pct(x):
    return round(x * 100, 1)


def gb(n):
    return round(n / 1e9, 1)


def human_bytes(n):
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(n) < 1000 or unit == "PB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1000
    return str(n)


def rate(n):
    return human_bytes(n) + "/s"


def ago(ts):
    s = max(0, time.time() - ts)
    if s < 90:
        return "刚刚"
    if s < 5400:
        return f"{int(s // 60)} 分钟前"
    if s < 172800:
        return f"{int(s // 3600)} 小时前"
    return f"{int(s // 86400)} 天前"


def iso_ts(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def tone(value, warn, bad):
    """Tone for a value where higher is worse."""
    return "bad" if value >= bad else "warn" if value >= warn else "ok"


def uptime(sec):
    d, h = int(sec // 86400), int(sec % 86400 // 3600)
    return f"{d}天{h}时" if d else f"{h}时"


# ---------------------------------------------------------------- infrastructure

def pve_resources():
    """Cluster-wide resources, fetched once for both nodes."""
    auth = {"Authorization": f"PVEAPIToken={env('PVE_TOKEN_ID')}={env('PVE_TOKEN_SECRET')}"}
    return {"rows": req(URL["pve"] + "/api2/json/cluster/resources", auth)["data"]}


def pve_node(name):
    def load():
        rows = sources.CACHE.get("int:pve", 20, pve_resources)
        if not rows.get("ok"):
            raise RuntimeError(rows.get("error") or "pve unavailable")
        rows = rows["rows"]
        node = next((r for r in rows if r.get("type") == "node" and r.get("node") == name), None)
        if not node:
            raise RuntimeError("node not found")
        if node.get("status") != "online":
            return {"metrics": [{"label": "状态", "value": "离线", "tone": "bad"}]}
        guests = [r for r in rows if r.get("type") in ("qemu", "lxc") and r.get("node") == name]
        run = [g for g in guests if g.get("status") == "running"]
        vm = sum(1 for g in run if g["type"] == "qemu")
        lxc = len(run) - vm
        cpu, mem = node.get("cpu", 0), node.get("mem", 0) / max(1, node.get("maxmem", 1))
        top = sorted(run, key=lambda g: -g.get("cpu", 0))[:3]
        return {
            "metrics": [{"label": "CPU", "value": pct(cpu), "unit": "%", "tone": tone(cpu, 0.7, 0.9)},
                        {"label": "内存", "value": pct(mem), "unit": "%", "tone": tone(mem, 0.8, 0.92)},
                        {"label": "运行中", "value": f"{vm} VM · {lxc} CT"}],
            "items": [{"title": g.get("name") or str(g.get("vmid")), "sub": "VM" if g["type"] == "qemu" else "LXC",
                       "right": f"{pct(g.get('cpu', 0))}%"} for g in top],
            "bar": {"value": round(mem, 3), "label": f"内存 {gb(node.get('mem', 0))} / {gb(node.get('maxmem', 0))} GB · 已运行 {uptime(node.get('uptime', 0))}"},
        }
    return load


def pbs():
    auth = {"Authorization": f"PBSAPIToken={env('PBS_TOKEN_ID')}:{env('PBS_TOKEN_SECRET')}"}
    stores = req(URL["pbs"] + "/api2/json/status/datastore-usage", auth)["data"]
    snaps = []
    for s in stores:
        snaps += [{**x, "store": s["store"]} for x in
                  req(URL["pbs"] + f"/api2/json/admin/datastore/{urllib.parse.quote(s['store'])}/snapshots", auth)["data"]]
    since = int(time.time()) - 86400
    tasks = req(URL["pbs"] + f"/api2/json/nodes/localhost/tasks?since={since}&limit=200", auth)["data"]
    failed = [t for t in tasks if t.get("status") not in (None, "OK") and not str(t.get("status", "")).startswith("WARNINGS")]
    latest = sorted(snaps, key=lambda x: -x.get("backup-time", 0))
    total = sum(s.get("total", 0) for s in stores)
    used = sum(s.get("used", 0) for s in stores)
    last = latest[0]["backup-time"] if latest else None
    return {
        "metrics": [{"label": "最近备份", "value": ago(last) if last else "无",
                     "tone": "ok" if last and time.time() - last < 36 * 3600 else "warn"},
                    {"label": "快照", "value": len(snaps)},
                    {"label": "24h 失败", "value": len(failed), "tone": "bad" if failed else "ok"}],
        "items": [{"title": f"{x.get('backup-type')}/{x.get('backup-id')}", "sub": x.get("comment") or x["store"],
                   "right": ago(x["backup-time"])} for x in latest[:3]],
        "bar": {"value": round(used / total, 3) if total else 0, "label": f"已用 {human_bytes(used)} / {human_bytes(total)}"},
    }


class TrueNAS:
    """Minimal JSON-RPC client for the TrueNAS websocket API (same as the old TrueNAS panel)."""

    def __init__(self, host, key):
        self.s = _INSECURE.wrap_socket(socket.create_connection((host, 443), timeout=TIMEOUT), server_hostname=host)
        nonce = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /api/current HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {nonce}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.s.recv(4096)
            if not chunk:
                raise OSError("handshake closed")
            buf += chunk
        if not buf.startswith(b"HTTP/1.1 101"):
            raise OSError("handshake rejected")
        self.buf, self.n = buf.split(b"\r\n\r\n", 1)[1], 0
        if self.call("auth.login_with_api_key", [key]) is not True:
            raise PermissionError("TrueNAS login failed")

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise OSError("socket closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send(self, data, op=1):
        mask, n = os.urandom(4), len(data)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
                                     if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _recv(self):
        parts = []
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload, op = self._read(n), b0 & 0x0F
            if op == 9:
                self._send(payload, 10)
                continue
            if op == 8:
                raise OSError("socket closed by server")
            if op in (0, 1, 2):
                parts.append(payload)
                if b0 & 0x80:
                    return b"".join(parts)

    def call(self, method, params=None):
        self.n += 1
        self._send(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or []}).encode())
        while True:
            msg = json.loads(self._recv())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result")

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


def truenas():
    t = TrueNAS(URL["truenas"], env("TRUENAS_API_KEY"))
    try:
        pools = t.call("pool.query")
        alerts = [a for a in t.call("alert.list") if not a.get("dismissed")]
        sets = t.call("pool.dataset.query", [[["pool", "in", [p["name"] for p in pools]], ["name", "in", [p["name"] for p in pools]]],
                                             {"extra": {"retrieve_children": False, "properties": ["used", "available"]}}])
    finally:
        t.close()
    used = sum(d["used"]["parsed"] for d in sets)
    avail = sum(d["available"]["parsed"] for d in sets)
    healthy = all(p.get("healthy") for p in pools)
    bad = [a for a in alerts if a.get("level") in ("CRITICAL", "ERROR", "ALERT", "EMERGENCY")]
    return {
        "metrics": [{"label": "存储池", "value": "健康" if healthy else "异常", "tone": "ok" if healthy else "bad"},
                    {"label": "已用", "value": pct(used / max(1, used + avail)), "unit": "%", "tone": tone(used / max(1, used + avail), 0.8, 0.9)},
                    {"label": "告警", "value": len(alerts), "tone": "bad" if bad else "warn" if alerts else "ok"}],
        "items": [{"title": (a.get("formatted") or a.get("klass") or "")[:80], "right": a.get("level", "").lower()} for a in alerts[:3]],
        "bar": {"value": round(used / max(1, used + avail), 3), "label": f"{', '.join(p['name'] for p in pools)} · 已用 {human_bytes(used)} / {human_bytes(used + avail)}"},
    }


def adguard(name):
    def load():
        s = req(URL[name] + "/control/stats", basic(env("ADGUARD_USERNAME"), env("ADGUARD_PASSWORD")))
        q, b = s.get("num_dns_queries", 0), s.get("num_blocked_filtering", 0)
        top = [next(iter(d.items())) for d in (s.get("top_blocked_domains") or [])[:3]]
        return {
            "metrics": [{"label": "查询", "value": q}, {"label": "拦截率", "value": round(b / q * 100, 1) if q else 0, "unit": "%"},
                        {"label": "平均", "value": round((s.get("avg_processing_time") or 0) * 1000, 1), "unit": "ms"}],
            "items": [{"title": d, "sub": "拦截最多", "right": str(n)} for d, n in top],
            "spark": (s.get("dns_queries") or [])[-24:],
        }
    return load


def kuma():
    body, _ = req(URL["kuma"] + "/metrics", basic(env("KUMA_USERNAME"), env("KUMA_PASSWORD")), raw=True)
    up, down = [], []
    for line in body.decode().splitlines():
        if not line.startswith("monitor_status{"):
            continue
        labels, value = line.rsplit(" ", 1)
        name = labels.split('monitor_name="', 1)[-1].split('"', 1)[0]
        (up if value.strip() in ("1", "1.0") else down).append(name)
    return {
        "metrics": [{"label": "在线", "value": f"{len(up)}/{len(up) + len(down)}", "tone": "bad" if down else "ok"},
                    {"label": "异常", "value": len(down), "tone": "bad" if down else "ok"}],
        "items": [{"title": n, "right": "离线"} for n in down[:3]] or [{"title": "全部正常", "sub": f"{len(up)} 个监控项"}],
    }


def vault():
    body, _ = req(URL["vault"] + "/v1/sys/health?standbyok=true&sealedcode=200&uninitcode=200", raw=True)
    h = json.loads(body)
    ok = h.get("initialized") and not h.get("sealed")
    return {"metrics": [{"label": "状态", "value": "已解封" if ok else "已封存", "tone": "ok" if ok else "bad"},
                        {"label": "版本", "value": h.get("version", "?")}]}


def glances():
    # Glances runs in an LXC whose memory figures are meaningless (limit below usage), so the
    # card shows the host CPU only: usage, load and clock.
    q = req(URL["glances"] + "/api/4/quicklook")
    load = req(URL["glances"] + "/api/4/load")
    cpu = q.get("cpu", 0)
    return {
        "metrics": [{"label": "CPU", "value": round(cpu, 1), "unit": "%", "tone": tone(cpu / 100, 0.7, 0.9)},
                    {"label": "负载", "value": round(load.get("min1", 0), 2)},
                    {"label": "频率", "value": round((q.get("cpu_hz_current") or 0) / 1e9, 1), "unit": "GHz"}],
        "bar": {"value": round(cpu / 100, 3), "label": (q.get("cpu_name") or "CPU")[:60]},
    }


def scrutiny():
    s = req(URL["scrutiny"] + "/api/summary")
    devices = list(((s.get("data") or {}).get("summary") or {}).values())
    failed = [d for d in devices if (d.get("device") or {}).get("device_status", 0) != 0]
    temps = [((d.get("smart") or {}).get("temp") or 0) for d in devices]
    return {
        "metrics": [{"label": "硬盘", "value": len(devices)},
                    {"label": "异常", "value": len(failed), "tone": "bad" if failed else "ok"},
                    {"label": "最高温度", "value": max(temps) if temps else 0, "unit": "°C", "tone": tone(max(temps or [0]), 50, 60)}],
        "items": [{"title": (d.get("device") or {}).get("model_name") or (d.get("device") or {}).get("device_name", "?"),
                   "sub": (d.get("device") or {}).get("device_name", ""), "right": f"{(d.get('smart') or {}).get('temp', '?')}°C"}
                  for d in sorted(devices, key=lambda d: -((d.get("smart") or {}).get("temp") or 0))[:3]],
    }


def syncthing():
    h = {"X-API-Key": env("SYNCTHING_API_KEY")}
    folders = req(URL["syncthing"] + "/rest/config/folders", h)
    conns = (req(URL["syncthing"] + "/rest/system/connections", h).get("connections") or {})
    comp = req(URL["syncthing"] + "/rest/db/completion", h)
    connected = sum(1 for c in conns.values() if c.get("connected"))
    items = []
    for f in folders[:3]:
        st = req(URL["syncthing"] + "/rest/db/status?folder=" + urllib.parse.quote(f["id"]), h)
        items.append({"title": f.get("label") or f["id"], "sub": st.get("state", ""), "right": human_bytes(st.get("globalBytes", 0))})
    return {
        "metrics": [{"label": "文件夹", "value": len(folders)},
                    {"label": "设备在线", "value": f"{connected}/{len(conns)}"},
                    {"label": "完成度", "value": round(comp.get("completion", 100), 1), "unit": "%"}],
        "items": items,
    }


def argocd():
    token = os.environ.get("ARGOCD_TOKEN") or sources.argocd_token()
    apps = req(URL["argocd"] + "/api/v1/applications", {"Authorization": "Bearer " + token}).get("items") or []
    rows = [{"name": a["metadata"]["name"], "sync": ((a.get("status") or {}).get("sync") or {}).get("status"),
             "health": ((a.get("status") or {}).get("health") or {}).get("status")} for a in apps]
    synced = sum(1 for r in rows if r["sync"] == "Synced")
    healthy = sum(1 for r in rows if r["health"] == "Healthy")
    return {
        "metrics": [{"label": "已同步", "value": f"{synced}/{len(rows)}", "tone": "ok" if synced == len(rows) else "warn"},
                    {"label": "健康", "value": f"{healthy}/{len(rows)}", "tone": "ok" if healthy == len(rows) else "bad"}],
        "items": [{"title": r["name"], "sub": r["health"], "right": r["sync"]} for r in sorted(rows, key=lambda r: (r["sync"] == "Synced", r["name"]))[:3]],
    }


# ---------------------------------------------------------------- media

def jellyfin_auth():
    # Jellyfin 10.11 only accepts the MediaBrowser header (X-Emby-Token is legacy and off).
    return {"Authorization": f'MediaBrowser Token="{env("JELLYFIN_API_KEY")}"'}


def jellyfin():
    h = jellyfin_auth()
    sessions = req(URL["jellyfin"] + "/Sessions?activeWithinSeconds=900", h)
    playing = [s for s in sessions if s.get("NowPlayingItem")]
    counts = req(URL["jellyfin"] + "/Items/Counts", h)
    items = []
    for s in playing[:3]:
        it = s["NowPlayingItem"]
        title = f"{it.get('SeriesName')} · {it.get('Name')}" if it.get("SeriesName") else it.get("Name", "?")
        pos, total = (s.get("PlayState") or {}).get("PositionTicks") or 0, it.get("RunTimeTicks") or 0
        items.append({"title": title, "sub": f"{s.get('UserName', '')} · {s.get('DeviceName', '')}",
                      "right": f"{round(pos / total * 100)}%" if total else ""})
    return {
        "metrics": [{"label": "正在播放", "value": len(playing), "tone": "ok"},
                    {"label": "电影", "value": counts.get("MovieCount", 0)},
                    {"label": "剧集", "value": counts.get("SeriesCount", 0)}],
        "items": items,
        "extra": {"episodes": counts.get("EpisodeCount", 0), "songs": counts.get("SongCount", 0)},
    }


def immich():
    h = {"x-api-key": env("IMMICH_API_KEY")}
    st = req(URL["immich"] + "/api/server/statistics", h)
    out = {"metrics": [{"label": "照片", "value": st.get("photos", 0)}, {"label": "视频", "value": st.get("videos", 0)},
                       {"label": "占用", "value": human_bytes(st.get("usage", 0))}],
           "extra": {"users": len(st.get("usageByUser") or [])}}
    try:  # needs the key's server.storage permission; the card works without the bar
        disk = req(URL["immich"] + "/api/server/storage", h)
        out["bar"] = {"value": round((disk.get("diskUsagePercentage") or 0) / 100, 3),
                      "label": f"磁盘 {disk.get('diskUse', '?')} / {disk.get('diskSize', '?')}"}
    except urllib.error.HTTPError:
        pass
    return out


def arr_calendar(name, kind):
    def load():
        h = {"X-Api-Key": env(f"{name.upper()}_API_KEY")}
        base = URL[name]
        today = dt.date.today()
        cal = req(f"{base}/api/v3/calendar?start={today}&end={today + dt.timedelta(days=7)}&includeSeries=true", h)
        queue = req(f"{base}/api/v3/queue?pageSize=3&includeSeries=true&includeMovie=true", h)
        library = len(req(f"{base}/api/v3/{'series' if kind == 'tv' else 'movie'}", h))
        rows = []
        for c in cal[:3]:
            if kind == "tv":
                when = iso_ts(c.get("airDateUtc"))
                rows.append({"title": (c.get("series") or {}).get("title", "?"),
                             "sub": f"S{c.get('seasonNumber', 0):02d}E{c.get('episodeNumber', 0):02d} {c.get('title', '')}".strip(),
                             "right": dt.datetime.fromtimestamp(when).strftime("%m-%d") if when else ""})
            else:
                date = c.get("digitalRelease") or c.get("physicalRelease") or c.get("inCinemas") or ""
                rows.append({"title": c.get("title", "?"), "sub": str(c.get("year", "")), "right": date[5:10]})
        return {
            "metrics": [{"label": "7 天内", "value": len(cal)},
                        {"label": "下载队列", "value": queue.get("totalRecords", 0), "tone": "ok"},
                        {"label": "剧集" if kind == "tv" else "电影", "value": library}],
            "items": rows,
        }
    return load


def prowlarr():
    h = {"X-Api-Key": env("PROWLARR_API_KEY")}
    idx = req(URL["prowlarr"] + "/api/v1/indexer", h)
    health = req(URL["prowlarr"] + "/api/v1/health", h)
    enabled = [i for i in idx if i.get("enable")]
    issues = [x for x in health if x.get("type") in ("warning", "error")]
    return {
        "metrics": [{"label": "索引站", "value": f"{len(enabled)}/{len(idx)}"},
                    {"label": "问题", "value": len(issues), "tone": "bad" if any(x.get("type") == "error" for x in issues) else "warn" if issues else "ok"}],
        "items": [{"title": (x.get("message") or "")[:80], "right": x.get("type", "")} for x in issues[:3]],
    }


def qbittorrent():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    base = URL["qbittorrent"]
    form = urllib.parse.urlencode({"username": env("QBIT_USERNAME"), "password": env("QBIT_PASSWORD")}).encode()
    body, _ = req(base + "/api/v2/auth/login", {"Referer": base, "Origin": base, "Content-Type": "application/x-www-form-urlencoded"},
                  data=form, raw=True, opener=opener)
    # qBittorrent 4 answers "Ok."; 5 answers 204 with no body. Either way success sets a session
    # cookie (SID, or QBT_SID_<port> in 5.x).
    if body.strip() == b"Fails." or not any("SID" in c.name for c in jar):
        raise PermissionError("qBittorrent login rejected")
    info = req(base + "/api/v2/transfer/info", opener=opener)
    active = req(base + "/api/v2/torrents/info?filter=active&sort=dlspeed&reverse=true", opener=opener)
    total = req(base + "/api/v2/torrents/info", opener=opener)
    return {
        "metrics": [{"label": "下载", "value": rate(info.get("dl_info_speed", 0))},
                    {"label": "上传", "value": rate(info.get("up_info_speed", 0))},
                    {"label": "活动", "value": f"{len(active)}/{len(total)}"}],
        "items": [{"title": t.get("name", "?")[:70], "sub": rate(t.get("dlspeed", 0)), "right": f"{round(t.get('progress', 0) * 100)}%"}
                  for t in active[:3]],
    }


# ---------------------------------------------------------------- documents and reading

def paperless():
    h = {"Authorization": "Token " + env("PAPERLESS_TOKEN")}
    st = req(URL["paperless"] + "/api/statistics/", h)
    latest = req(URL["paperless"] + "/api/documents/?ordering=-added&page_size=3&fields=title,added,correspondent__name", h)
    return {
        "metrics": [{"label": "收件箱", "value": st.get("documents_inbox") or 0, "tone": "warn" if st.get("documents_inbox") else "ok"},
                    {"label": "文档", "value": st.get("documents_total", 0)},
                    {"label": "标签", "value": st.get("tag_count", 0)}],
        "items": [{"title": d.get("title", "?"), "right": ago(iso_ts(d.get("added")) or time.time())} for d in latest.get("results", [])[:3]],
        "extra": {"correspondents": st.get("correspondent_count", 0), "document_types": st.get("document_type_count", 0)},
    }


def readeck():
    h = {"Authorization": "Bearer " + env("READECK_TOKEN"), "Host": "readeck.tools.svc"}
    body, headers = req(URL["readeck"] + "/api/bookmarks?is_archived=false&limit=3", h, raw=True)
    marks = json.loads(body)
    unread = int(headers.get("Total-Count") or len(marks))
    return {
        "metrics": [{"label": "未读", "value": unread, "tone": "warn" if unread > 20 else "ok"}],
        "items": [{"title": m.get("title") or m.get("url", "?"), "sub": m.get("site_name") or "",
                   "right": f"{m.get('reading_time', '')} 分钟" if m.get("reading_time") else ""} for m in marks[:3]],
    }


def freshrss():
    base = URL["freshrss"] + "/api/greader.php"
    form = urllib.parse.urlencode({"Email": env("FRESHRSS_USERNAME"), "Passwd": env("FRESHRSS_API_PASSWORD")}).encode()
    body, _ = req(base + "/accounts/ClientLogin", {"Content-Type": "application/x-www-form-urlencoded"}, data=form, raw=True)
    auth = next((line[5:] for line in body.decode().splitlines() if line.startswith("Auth=")), None)
    if not auth:
        raise PermissionError("FreshRSS login rejected")
    h = {"Authorization": "GoogleLogin auth=" + auth}
    counts = req(base + "/reader/api/0/unread-count?output=json", h)
    unread = max((int(c.get("count", 0)) for c in counts.get("unreadcounts", [])
                  if c.get("id", "").endswith("/state/com.google/reading-list")), default=counts.get("max", 0))
    stream = req(base + "/reader/api/0/stream/contents/user/-/state/com.google/reading-list"
                 "?xt=user/-/state/com.google/read&n=3&output=json", h)
    return {
        "metrics": [{"label": "未读", "value": unread, "tone": "warn" if unread > 200 else "ok"},
                    {"label": "订阅", "value": sum(1 for c in counts.get("unreadcounts", []) if c.get("id", "").startswith("feed/"))}],
        "items": [{"title": i.get("title", "?"), "sub": (i.get("origin") or {}).get("title", ""),
                   "right": ago(i.get("published", time.time()))} for i in stream.get("items", [])[:3]],
    }


def changedetection():
    watches = req(URL["changedetection"] + "/api/v1/watch", {"x-api-key": env("CHANGEDETECTION_API_KEY")})
    rows = list(watches.values()) if isinstance(watches, dict) else []
    unviewed = [w for w in rows if not w.get("viewed", True)]
    recent = sorted(rows, key=lambda w: -(w.get("last_changed") or 0))
    return {
        "metrics": [{"label": "监控", "value": len(rows)}, {"label": "未读变化", "value": len(unviewed), "tone": "warn" if unviewed else "ok"}],
        "items": [{"title": w.get("title") or urllib.parse.urlsplit(w.get("url", "")).netloc or "?",
                   "right": ago(w["last_changed"]) if w.get("last_changed") else "无变化"} for w in recent[:3]],
    }


# ---------------------------------------------------------------- development and AI

def stars():
    d = sources.load_stars()
    items = d.get("github") or []
    return {
        "metrics": [{"label": "最快升温", "value": f"+{items[0].get('delta', 0)}" if items else "—"},
                    {"label": "窗口", "value": d.get("window") or 15, "unit": "天"}],
        "items": [{"title": i.get("name", "?"), "sub": (i.get("description") or "")[:60], "right": f"+{i.get('delta', 0)}"} for i in items[:3]],
        "spark": [max(0, x) for x in (items[0].get("daily") or [])][-30:] if items else [],
    }


def ai_usage():
    d = sources.CACHE.get("ai", 60, sources.load_ai)
    if not d.get("ok"):
        raise RuntimeError(d.get("error") or "ai usage unavailable")
    s = d.get("sum") or {}
    today = (d.get("activity") or {}).get("today") or {}
    daily = [round(sum((x.get("by_node") or {}).values()), 2) for x in (d.get("daily") or [])][-14:]
    return {
        "metrics": [{"label": "今天", "value": f"${s.get('today', 0):.1f}"},
                    {"label": "近 7 天", "value": f"${s.get('week', 0):.1f}"},
                    {"label": "提示", "value": today.get("prompts", 0)}],
        "items": [{"title": n["name"], "right": f"${n.get('today', 0):.1f}"} for n in (d.get("nodes") or [])[:3]],
        "spark": daily,
    }


def cicd():
    d = sources.CACHE.get("cicd", 60, sources.load_cicd)
    if not d.get("ok"):
        raise RuntimeError(d.get("error") or "ci/cd unavailable")
    runs, apps = d.get("runs") or [], d.get("apps") or []
    last = runs[0] if runs else {}
    concl = last.get("conclusion") or last.get("status") or "—"
    healthy = sum(1 for a in apps if a.get("health") == "Healthy")
    return {
        "metrics": [{"label": "最近构建", "value": {"success": "成功", "failure": "失败", "in_progress": "进行中"}.get(concl, concl),
                     "tone": "ok" if concl == "success" else "bad" if concl == "failure" else "warn"},
                    {"label": "应用健康", "value": f"{healthy}/{len(apps)}", "tone": "ok" if healthy == len(apps) else "bad"}],
        "items": [{"title": r.get("title", "")[:60], "sub": r.get("sha", ""),
                   "right": {"success": "✓", "failure": "✗"}.get(r.get("conclusion"), r.get("status", ""))} for r in runs[:3]],
    }


# ---------------------------------------------------------------- registry

# app id -> (cache seconds, loader)
INTEGRATIONS = {
    "pve01": (30, pve_node("pve01")),
    "pve02": (30, pve_node("pve02")),
    "pbs": (300, pbs),
    "truenas": (120, truenas),
    "adguard-a": (60, adguard("adguard-a")),
    "adguard-b": (60, adguard("adguard-b")),
    "uptime-kuma": (60, kuma),
    "vault": (60, vault),
    "glances": (30, glances),
    "scrutiny": (600, scrutiny),
    "syncthing": (120, syncthing),
    "argo-cd": (60, argocd),
    "jellyfin": (30, jellyfin),
    "immich": (300, immich),
    "sonarr": (300, arr_calendar("sonarr", "tv")),
    "radarr": (300, arr_calendar("radarr", "movie")),
    "prowlarr": (300, prowlarr),
    "qbittorrent": (20, qbittorrent),
    "paperless": (120, paperless),
    "readeck": (120, readeck),
    "freshrss": (120, freshrss),
    "change-detection": (120, changedetection),
    "star-monitor": (300, stars),
    "ai-usage": (60, ai_usage),
    "ci-cd": (60, cicd),
}


def _one(app_id):
    ttl, fn = INTEGRATIONS[app_id]

    def guarded():
        try:
            return fn()
        except Missing as m:
            return {"error": f"未配置凭据 {m.args[0]}"}

    d = sources.CACHE.get(f"app:{app_id}", ttl, guarded)
    if not d.get("ok") and "error" in d:
        return {"error": "暂时取不到数据"}
    out = {k: v for k, v in d.items() if k not in ("ok", "at", "stale")}
    if d.get("stale"):
        out["stale"] = True
    return out


def load_appinfo():
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        apps = dict(zip(INTEGRATIONS, pool.map(_one, INTEGRATIONS)))
    return {"apps": apps}
