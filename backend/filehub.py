"""filehub: the 文件 page's file service (homelab develop.md 23.1). Phase 2: browse, preview, download.

Storages come from FILEHUB_STORAGES (JSON, a ConfigMap): TrueNAS datasets mounted into the pod over
NFS ("local") and the machines' home and data directories over SFTP ("sftp", through `rclone rcd`
running next to this process on 127.0.0.1). The SFTP key is restricted on every host to
`sftp-server -R`, so nothing can be written there in this phase; local mounts are read-only too.

Every request is checked here before anything is read:
  - the storage id must be configured, and the path is normalised inside the storage root (no "..");
  - credential paths are blocked anywhere in the tree (BLOCKED_DIRS / BLOCKED_FILES): they are not
    listed and cannot be read, even if asked for by name. The SFTP key can technically read the whole
    home, so this check is the boundary for those paths;
  - no path may pass through a symlink at any depth (check_no_links: lstat per component locally; over
    SFTP each component must be a real entry of its parent's listing, which rclone builds without links);
  - Windows tricks (trailing dots/spaces, ADS ":", 8.3 "~1" names) are refused;
  - dotfiles are hidden unless ?hidden=1.
Only the dashboard backend may call this service (NetworkPolicy and Istio AuthorizationPolicy); it has
already checked the Authentik login and passes the user in X-Filehub-User for the log.

  GET /storages                       configured storages, online state and free space where known
  GET /list?s=<id>&p=<path>[&hidden=1] one directory
  GET /file?s=<id>&p=<path>[&dl=1]     file content (Range supported), as a download with dl=1
"""
import concurrent.futures
import datetime
import http.server
import json
import mimetypes
import os
import posixpath
import re
import shutil
import socketserver
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PORT = int(os.environ.get("PORT", "8090"))
RCLONE = os.environ.get("RCLONE", "/usr/local/bin/rclone")
RC = "http://127.0.0.1:5572"
SSH_KEY = os.environ.get("FILEHUB_SSH_KEY", "/secret/ssh/id_ed25519")
KNOWN_HOSTS = os.environ.get("FILEHUB_KNOWN_HOSTS", "/secret/ssh/known_hosts")
CHUNK = 256 * 1024

# Credential and secret stores, matched case-insensitively on any path component (directories) or on
# the file name (files), anywhere below a storage root.
BLOCKED_DIRS = {".ssh", ".gnupg", ".aws", ".kube", ".docker", ".password-store", "keychains", ".azure", ".gcloud",
                ".config/gh", ".config/gcloud", ".codex", ".vault", "credentials", ".terraform.d", ".tailscale",
                ".config/rclone", ".config/sops", ".local/share/keyrings", ".mozilla", ".pki", ".git", ".claude",
                # Windows credential stores, matched by their last two components so a legacy junction
                # ("Application Data", "Local Settings") cannot reach them under another name; the
                # junctions themselves are refused too.
                "microsoft/credentials", "microsoft/protect", "microsoft/vault", "microsoft/crypto",
                "application data", "local settings"}
BLOCKED_FILES = re.compile(
    r"^(\.homelab.*|\.env(\..*)?|\.credentials\.json|\.claude\.json|\.netrc|\.git-credentials|\.npmrc|\.pypirc|"
    r"\.vault-token|\.pgpass|\.my\.cnf|id_(rsa|dsa|ecdsa|ed25519)(-cert)?(\.pub)?|.*\.(pem|key|p12|pfx|kdbx|keychain-db)|"
    r"auth\.json|credentials(\.json)?|secrets?\.(json|ya?ml|toml)|kubeconfig|.*\.tfstate(\.backup)?|"
    r"terraform\.tfvars|.*\.ovpn|wg\d*\.conf|.*_history|\.(bash|zsh)rc|\.profile|\.zshenv|\.zprofile|\.bash_profile|\.bash_login|login data|cookies(\.sqlite)?|web data|key[34]\.db|logins\.json)$", re.I)


def load_storages():
    with open(os.environ.get("FILEHUB_STORAGES", "/config/storages.json"), encoding="utf-8") as f:
        items = json.load(f)
    return {s["id"]: s for s in items}


STORAGES = {}  # loaded in main(); tests set it directly


def blocked(rel):
    """True when a storage-relative path is, or lies inside, a credential path."""
    parts = [p for p in rel.lower().split("/") if p]
    for i in range(len(parts)):  # every 1- to 4-component window ending at i, at any depth
        if any("/".join(parts[j:i + 1]) in BLOCKED_DIRS for j in range(max(0, i - 3), i + 1)):
            return True
    return bool(parts) and bool(BLOCKED_FILES.match(parts[-1]))


def resolve(sid, path):
    """(storage, normalised path relative to its root) or raises ValueError."""
    s = STORAGES.get(sid)
    if not s:
        raise ValueError("unknown storage")
    rel = posixpath.normpath("/" + (path or "").replace("\\", "/")).lstrip("/")
    if rel in (".", ""):
        rel = ""
    if rel == ".." or rel.startswith("../") or "\x00" in rel:
        raise ValueError("bad path")
    # Windows (win-station) drops trailing dots and spaces and knows ADS (":") and 8.3 short names
    # ("KUBE~1"); any of these could dodge the blocklist, so they are refused outright.
    for part in rel.split("/") if rel else []:
        if ":" in part or re.search(r"~\d", part) or part != part.rstrip(". ") or not part.strip(". "):
            raise ValueError("bad path")
    if blocked(rel):
        raise PermissionError("blocked path")
    return s, rel


LISTING = {}  # (storage, dir) -> (time, {name: is_dir}); real entries only (rclone skips symlinks)
LISTING_TTL = 20


def parse_time(t):
    """rclone ModTime (RFC 3339, up to nanoseconds, any offset) -> unix seconds."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)?$", t)
    if not m:
        return 0
    return int(datetime.datetime.fromisoformat(m.group(1) + (m.group(2) or "Z").replace("Z", "+00:00")).timestamp())


def real_entries(s, rel, fresh=False):
    key = (s["id"], rel)
    hit = LISTING.get(key)
    if hit and not fresh and time.time() - hit[0] < LISTING_TTL:
        return hit[1]
    if len(LISTING) > 2000:  # bounded: browsing adds one entry per directory
        LISTING.clear()
    fs, path = remote(s, rel)
    got = rc("operations/list", {"fs": fs, "remote": path, "opt": {"noMimeType": True, "noModTime": True}}, timeout=45)
    names = {e["Name"]: bool(e.get("IsDir")) for e in got.get("list") or []}
    LISTING[key] = (time.time(), names)
    return names


def check_no_links(s, rel, want_dir):
    """Refuse a path that passes through a symlink anywhere, not only at its end.

    Local (NFS): lstat every component. SFTP: every component must appear in its parent's listing,
    and rclone (skip_links) leaves symlinks out of listings, so a link never validates. Raises
    FileNotFoundError, which the caller reports as missing.
    """
    parts = rel.split("/") if rel else []
    if s["type"] == "local":
        cur = s["root"]
        for i, part in enumerate(parts):
            cur = os.path.join(cur, part)
            st = os.lstat(cur)
            if stat.S_ISLNK(st.st_mode):
                raise FileNotFoundError
            last = i == len(parts) - 1
            if not last and not stat.S_ISDIR(st.st_mode):
                raise FileNotFoundError
            if last and stat.S_ISDIR(st.st_mode) != want_dir:
                raise FileNotFoundError
        root = os.path.realpath(s["root"])
        if os.path.commonpath([root, os.path.realpath(cur)]) != root:
            raise FileNotFoundError
        return
    for i, part in enumerate(parts):
        parent = "/".join(parts[:i])
        # Reading a file re-checks without the cache, so a directory swapped for a link is caught.
        names = real_entries(s, parent, fresh=not want_dir)
        last = i == len(parts) - 1
        if part not in names or (not last and not names[part]) or (last and names[part] != want_dir):
            raise FileNotFoundError


def remote(s, rel):
    """rclone fs string and remote path for a storage."""
    root = s["root"].rstrip("/")
    if s["type"] == "local":
        return root, rel
    return f'{s["id"]}:{root}', rel


# ---------------------------------------------------------------- rclone rcd

def write_rclone_conf(path):
    lines = []
    for s in STORAGES.values():
        if s["type"] != "sftp":
            continue
        lines += [f'[{s["id"]}]', "type = sftp", f'host = {s["host"]}', f'user = {s["user"]}', f"key_file = {SSH_KEY}",
                  f"known_hosts_file = {KNOWN_HOSTS}", "host_key_algorithms = ssh-ed25519",  # known_hosts pins ed25519 only
                  "shell_type = none", "disable_hashcheck = true",
                  "skip_links = true", "idle_timeout = 2m", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def start_rclone():
    conf = "/tmp/rclone.conf"
    write_rclone_conf(conf)
    cmd = [RCLONE, "rcd", "--rc-addr", "127.0.0.1:5572", "--rc-no-auth", "--rc-serve", "--config", conf, "--skip-links",
           "--contimeout", "8s", "--timeout", "60s", "--log-level", "NOTICE", "--cache-dir", "/tmp/rclone-cache"]
    proc = subprocess.Popen(cmd)
    for _ in range(50):
        try:
            urllib.request.urlopen(urllib.request.Request(RC + "/rc/noop", data=b"{}", headers={"Content-Type": "application/json"}), timeout=1)
            return proc
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("rclone rcd did not start")


def rc(method, args, timeout=30):
    req = urllib.request.Request(f"{RC}/{method}", data=json.dumps(args).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", "")
        except Exception:
            msg = str(e)
        raise IOError(msg) from None


# ---------------------------------------------------------------- operations

def list_dir(s, rel, hidden):
    check_no_links(s, rel, want_dir=True)
    out = []
    if s["type"] == "local":
        base = os.path.join(s["root"], rel)
        with os.scandir(base) as it:
            for e in it:
                st = e.stat(follow_symlinks=False)
                if e.is_symlink():
                    continue
                out.append({"name": e.name, "dir": e.is_dir(follow_symlinks=False), "size": 0 if e.is_dir(follow_symlinks=False) else st.st_size,
                            "mtime": int(st.st_mtime)})
    else:
        fs, path = remote(s, rel)
        got = rc("operations/list", {"fs": fs, "remote": path, "opt": {"noMimeType": True}}, timeout=45)
        for e in got.get("list") or []:
            mt = parse_time(e.get("ModTime") or "")
            out.append({"name": e["Name"], "dir": bool(e.get("IsDir")), "size": max(0, e.get("Size") or 0), "mtime": mt})
    rows = []
    for e in out:
        child = (rel + "/" + e["name"]).lstrip("/")
        if blocked(child) or (not hidden and e["name"].startswith(".")):
            continue
        rows.append(e)
    rows.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return rows


def storages_view():
    out = []
    for s in STORAGES.values():
        row = {k: s.get(k) for k in ("id", "label", "group", "type", "readonly", "kind")}
        row["readonly"] = True  # phase 2: everything is read-only
        if s["type"] == "local":
            # A hard NFS mount blocks while TrueNAS is down: never wait on it in the request.
            fut = POOL.submit(os.statvfs, s["root"])
            try:
                st = fut.result(timeout=2)
                row.update(online=True, total=st.f_blocks * st.f_frsize, free=st.f_bavail * st.f_frsize)
            except Exception:
                row.update(online=False)
        else:
            row["online"] = PROBE.get(s["id"])
        out.append(row)
    return out


PROBE = {}
POOL = concurrent.futures.ThreadPoolExecutor(max_workers=8)
RCLONE_PROC = None


def probe_loop():
    """SFTP hosts can be off (mbp, ubuntu-5090, win-station): check each one in the background."""
    while True:
        for s in [x for x in STORAGES.values() if x["type"] == "sftp"]:
            fs, path = remote(s, "")
            try:
                rc("operations/list", {"fs": fs, "remote": path, "opt": {"dirsOnly": True, "noModTime": True}}, timeout=12)
                PROBE[s["id"]] = True
            except Exception:
                PROBE[s["id"]] = False
        time.sleep(60)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def audit(self, action, sid, rel, result):
        user = self.headers.get("X-Filehub-User", "?")
        print(json.dumps({"at": int(time.time()), "user": user, "action": action, "storage": sid, "path": rel, "result": result},
                         ensure_ascii=False), flush=True)

    def do_GET(self):
        self.headers_sent = False  # the handler object is reused across keep-alive requests
        url = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        if url.path == "/healthz":  # dead rclone = unhealthy, so the pod is restarted
            alive = RCLONE_PROC is None or RCLONE_PROC.poll() is None
            return self.send_json(200 if alive else 503, {"ok": alive})
        if url.path == "/storages":
            return self.send_json(200, {"ok": True, "storages": storages_view()})
        if url.path not in ("/list", "/file"):
            return self.send_json(404, {"ok": False, "error": "not found"})
        sid = q.get("s", "")
        try:
            s, rel = resolve(sid, q.get("p", ""))
        except PermissionError:
            self.audit(url.path[1:], sid, q.get("p", ""), "blocked")
            return self.send_json(403, {"ok": False, "error": "这个路径受保护（凭据文件）"})
        except ValueError as e:
            return self.send_json(400, {"ok": False, "error": str(e)})
        try:
            if url.path == "/list":
                return self.send_json(200, {"ok": True, "storage": sid, "path": rel, "entries": list_dir(s, rel, q.get("hidden") == "1")})
            self.audit("download" if q.get("dl") == "1" else "read", sid, rel, "ok")
            return self.send_file(s, rel, q.get("dl") == "1")
        except Exception as e:
            if self.headers_sent:  # mid-body: a second response would corrupt the stream; just end it
                self.close_connection = True
                return
            if isinstance(e, FileNotFoundError):
                return self.send_json(404, {"ok": False, "error": "不存在"})
            if isinstance(e, (IOError, OSError)):
                return self.send_json(502, {"ok": False, "error": str(e)[:300] or "读取失败"})
            raise

    headers_sent = False

    def end_headers(self):
        super().end_headers()
        self.headers_sent = True

    def send_file(self, s, rel, download):
        name = posixpath.basename(rel) or "file"
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        check_no_links(s, rel, want_dir=False)
        if s["type"] == "local":
            path = os.path.join(s["root"], rel)
            st = os.lstat(path)
            size, start, end = st.st_size, 0, st.st_size - 1
            m = re.match(r"bytes=(\d*)-(\d*)$", rng or "")
            if m and size:
                if m.group(1):
                    start, end = int(m.group(1)), min(size - 1, int(m.group(2)) if m.group(2) else size - 1)
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if m and size else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(max(0, end - start + 1)))
            if m and size:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.disposition(name, download)
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    buf = f.read(min(CHUNK, left))
                    if not buf:
                        break
                    self.wfile.write(buf)
                    left -= len(buf)
            return
        # SFTP: rclone's own HTTP serving of [remote:path] handles Range.
        fs, path = remote(s, rel)
        url = f"{RC}/[{urllib.parse.quote(fs, safe='')}]/{urllib.parse.quote(path)}"
        req = urllib.request.Request(url, headers={"Range": rng} if rng else {})
        try:
            up = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise FileNotFoundError from None
            raise IOError(f"rclone {e.code}") from None
        with up:
            self.send_response(up.status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            for h in ("Content-Length", "Content-Range"):
                if up.headers.get(h):
                    self.send_header(h, up.headers[h])
            self.disposition(name, download)
            self.end_headers()
            shutil.copyfileobj(up, self.wfile, CHUNK)

    def disposition(self, name, download):
        kind = "attachment" if download else "inline"
        self.send_header("Content-Disposition", f"{kind}; filename*=UTF-8''{urllib.parse.quote(name)}")
        # Preview must never run content as this origin's script: sandbox it, no sniffing.
        self.send_header("X-Content-Type-Options", "nosniff")
        if mimetypes.guess_type(name)[0] != "application/pdf":  # a sandboxed PDF is refused by Chrome's viewer
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'")


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    STORAGES.update(load_storages())
    global RCLONE_PROC
    if any(s["type"] == "sftp" for s in STORAGES.values()):
        RCLONE_PROC = start_rclone()
        threading.Thread(target=probe_loop, daemon=True).start()
    print(f"filehub: {len(STORAGES)} storages on :{PORT}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    sys.exit(main())
