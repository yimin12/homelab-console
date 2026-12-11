"""Backend tests: auth, static serving, topics, the event stream and the health check. No network."""
import http.client
import http.server
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request

os.environ.setdefault("STATIC_DIR", tempfile.mkdtemp())
import app  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(os.path.join(app.STATIC, "assets"), exist_ok=True)
        with open(os.path.join(app.STATIC, "index.html"), "w") as f:
            f.write("<!doctype html><title>t</title>")
        with open(os.path.join(app.STATIC, "assets", "a.js"), "w") as f:
            f.write("1")
        with open(os.path.join(app.STATIC, "favicon.svg"), "w") as f:
            f.write("<svg/>")
        with open(os.path.join(app.STATIC, "assets", "pdf.worker.min-x.mjs"), "w") as f:
            f.write("export {}")
        app.TOPICS["fake"] = (1, lambda: {"ok": True, "n": Base.counter})
        cls.port = free_port()
        cls.srv = app.Server(("127.0.0.1", cls.port), app.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    counter = 0

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def get(self, path, user="alice", timeout=5):
        headers = {"X-Authentik-Username": user} if user else {}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()


class AuthAndStatic(Base):
    def pipeline(self, raw):
        """Send raw bytes on one connection and return everything the server answers."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as c:
            c.sendall(raw)
            out = b""
            try:
                while chunk := c.recv(65536):
                    out += chunk
            except (socket.timeout, ConnectionResetError):
                pass
        return out

    def test_unread_body_is_never_parsed_as_a_second_request(self):
        smuggled = b"GET /api/whoami HTTP/1.1\r\nHost: x\r\nX-Authentik-Username: forged\r\n\r\n"
        for first in (
            # rejected POST (no X-Requested-With): body never read
            b"POST /api/agents/messages HTTP/1.1\r\nHost: x\r\nX-Authentik-Username: alice\r\n"
            b"Content-Type: text/plain\r\nContent-Length: %d\r\n\r\n" % len(smuggled),
            # GET with a body: never read
            b"GET /healthz HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(smuggled),
        ):
            out = self.pipeline(first + smuggled)
            self.assertEqual(out.count(b"HTTP/1.1 "), 1, out[:300])
            self.assertNotIn(b"forged", out)

    def test_duplicate_or_empty_framing_headers_close(self):
        smuggled = b"GET /api/whoami HTTP/1.1\r\nHost: x\r\nX-Authentik-Username: forged\r\n\r\n"
        for first in (
            b"GET /healthz HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\nContent-Length: %d\r\n\r\n" % len(smuggled),
            b"GET /healthz HTTP/1.1\r\nHost: x\r\nTransfer-Encoding:\r\n\r\n",
        ):
            out = self.pipeline(first + smuggled)
            self.assertNotIn(b"forged", out)

    def test_closing_responses_say_so(self):
        out = self.pipeline(b"POST /api/agents/messages HTTP/1.1\r\nHost: x\r\nX-Authentik-Username: alice\r\n"
                            b"Content-Length: 0\r\n\r\n")
        self.assertIn(b"\r\nConnection: close\r\n", out)

    def test_chunked_bodies_are_refused(self):
        out = self.pipeline(b"GET /healthz HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
                            b"GET /api/whoami HTTP/1.1\r\nHost: x\r\nX-Authentik-Username: forged\r\n\r\n")
        self.assertTrue(out.startswith(b"HTTP/1.1 400"), out[:100])
        self.assertNotIn(b"forged", out)

    def test_bodyless_get_keeps_the_connection_alive(self):
        req = b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n"
        last = b"GET /healthz HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
        self.assertEqual(self.pipeline(req + last).count(b"HTTP/1.1 200"), 2)

    def test_health_needs_no_auth(self):
        self.assertEqual(self.get("/healthz", user=None)[0], 200)

    def test_everything_else_needs_authentik_header(self):
        self.assertEqual(self.get("/", user=None)[0], 401)
        self.assertEqual(self.get("/api/whoami", user=None)[0], 401)

    def test_whoami(self):
        code, _, body = self.get("/api/whoami")
        self.assertEqual((code, json.loads(body)["username"]), (200, "alice"))

    def test_client_routes_get_index_and_missing_assets_404(self):
        code, headers, body = self.get("/infra")
        self.assertEqual(code, 200)
        self.assertIn(b"<!doctype html>", body)
        csp = headers["Content-Security-Policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        # Only the page's own PDF preview may be framed (the Obsidian panel no longer frames the web Obsidian).
        self.assertEqual([d for d in csp.split("; ") if d.startswith("frame-src")], ["frame-src 'self'"])
        self.assertEqual(self.get("/nope.js")[0], 404)

    def test_hashed_assets_are_immutable(self):
        code, headers, _ = self.get("/assets/a.js")
        self.assertEqual(code, 200)
        self.assertIn("immutable", headers["Cache-Control"])

    def test_index_revalidates_with_etag(self):
        code, headers, _ = self.get("/")
        self.assertEqual((code, headers["Cache-Control"]), (200, "no-cache"))
        etag = headers["ETag"]
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/infra",
                                     headers={"X-Authentik-Username": "alice", "If-None-Match": f'"x", W/{etag}'})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 304)
        self.assertEqual(ctx.exception.read(), b"")
        self.assertEqual(ctx.exception.headers["ETag"], etag)

    def test_public_files_cache_a_day(self):
        code, headers, body = self.get("/favicon.svg")
        self.assertEqual((code, body), (200, b"<svg/>"))
        self.assertIn("private, max-age=86400", headers["Cache-Control"])
        self.assertTrue(headers["ETag"].startswith('"'))

    def test_stale_etag_gets_full_body(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/favicon.svg",
                                     headers={"X-Authentik-Username": "alice", "If-None-Match": '"old"'})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual((r.status, r.read()), (200, b"<svg/>"))

    def test_module_worker_is_javascript(self):
        # pdf.js's worker (the 文件 page's PDF reader) only starts when served as JavaScript.
        code, headers, _ = self.get("/assets/pdf.worker.min-x.mjs")
        self.assertEqual(code, 200)
        self.assertEqual(headers["Content-Type"], "text/javascript; charset=utf-8")

    def test_csp_frames_and_scripts_stay_self(self):
        code, headers, _ = self.get("/")
        csp = headers["Content-Security-Policy"]
        self.assertIn("script-src 'self';", csp)
        self.assertIn("frame-src 'self';", csp)
        self.assertNotIn("blob:", csp.replace("media-src 'self' blob:;", ""))  # only transcoded video uses blob:

    def test_static_needs_auth(self):
        os.makedirs(os.path.join(app.STATIC, "icons"), exist_ok=True)
        for name in ("icons/authentik.svg", "globe/earth.jpg"):
            os.makedirs(os.path.dirname(os.path.join(app.STATIC, name)), exist_ok=True)
            with open(os.path.join(app.STATIC, name), "w") as f:
                f.write("x")
        for path in ("/", "/index.html", "/infra", "/assets/a.js", "/icons/authentik.svg", "/globe/earth.jpg", "/api/whoami"):
            self.assertEqual(self.get(path, user=None)[0], 401, path)

    def test_public_files_are_exactly_these(self):
        # The proxy's skip_path_regex must list the same paths (homelab repo): change both together.
        self.assertEqual(app.PUBLIC_FILES, {"/sw.js", "/manifest.webmanifest", "/apple-touch-icon.png",
                                            "/favicon.svg", "/icon-192.png", "/icon-512.png"})

    def test_public_files_need_no_auth(self):
        for name in app.PUBLIC_FILES:
            if name != "/favicon.svg":  # Base wrote it already; the other tests read its content
                with open(os.path.join(app.STATIC, name.lstrip("/")), "w") as f:
                    f.write("x")
            self.assertEqual(self.get(name, user=None)[0], 200, name)
            self.assertEqual(self.get(name + "?v=2", user=None)[0], 200, name)

    def test_only_the_exact_public_paths(self):
        # Near misses of a public path stay behind the login: traversal, encoding, case, extra
        # slashes, suffixes and prefixes. None of them may reach a file or the app without a user.
        with open(os.path.join(app.STATIC, "secret.txt"), "w") as f:
            f.write("s")
        tries = [
            "/sw.js/../favicon.svg", "/favicon.svg/../secret.txt", "/favicon.svg/..%2fsecret.txt",
            "/icon-192.png/../../etc/passwd", "/%2e%2e/secret.txt", "/apple-touch-icon.png%2f..%2fsecret.txt",
            "/%66avicon.svg", "/favicon%2esvg", "/FAVICON.SVG", "/Apple-Touch-Icon.png", "//secret.txt", "//icons/favicon.svg",
            "/./favicon.svg", "/favicon.svg/", "/favicon.svg.bak", "/favicon.svg;x", "/favicon.svg%00",
            "/icon-192.png.map", "/icon-1920.png", "/icon-.png", "/apple-touch-icon-precomposed.png",
            "/apple-touch-icon.png/x", "/icons/favicon.svg", "/assets/../favicon.svg", "/secret.txt",
            "/manifest.webmanifest/../index.html", "/api/../favicon.svg",
        ]
        for path in tries:
            code, _, body = self.get(path, user=None)
            self.assertIn(code, (400, 401), path)
            self.assertNotEqual(body, b"s", path)
        # http.server itself folds leading slashes ("//favicon.svg" arrives as "/favicon.svg"): the same
        # public file, nothing more.
        self.assertEqual(self.get("//favicon.svg", user=None)[:3:2], (200, b"<svg/>"))

    def test_nul_in_path_is_400_not_a_dropped_connection(self):
        self.assertEqual(self.get("/%00")[0], 400)
        self.assertEqual(self.get("/assets/%00.js")[0], 400)
        self.assertEqual(self.get("/healthz")[0], 200)

    def test_no_path_traversal(self):
        code, _, body = self.get("/%2e%2e/%2e%2e/etc/passwd")
        self.assertNotIn(b"root:", body)
        self.assertIn(code, (200, 404))

    def test_unknown_topic(self):
        self.assertEqual(self.get("/api/topic/nope")[0], 404)
        self.assertEqual(self.get("/api/stream?topics=nope")[0], 400)


class Stream(Base):
    def test_snapshot_then_push_on_change(self):
        Base.counter = 1
        code, _, body = self.get("/api/topic/fake")
        self.assertEqual(json.loads(body)["n"], 1)
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/stream?topics=fake",
                                     headers={"X-Authentik-Username": "alice"})
        with urllib.request.urlopen(req, timeout=10) as r:
            self.assertEqual(r.headers["Content-Type"].split(";")[0], "text/event-stream")
            events = []
            Base.counter = 2  # the hub reloads every second while subscribed
            deadline = time.time() + 8
            while time.time() < deadline and len(events) < 2:
                line = r.readline().decode().strip()
                if line.startswith("data: "):
                    events.append(json.loads(line[6:])["n"])
            self.assertEqual(events[:2], [1, 2])


class Ping(unittest.TestCase):
    def test_any_answer_below_500_is_up(self):
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(401 if self.path == "/locked" else 503)
                self.send_header("Content-Length", "0")
                self.end_headers()

        port = free_port()
        srv = http.server.HTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.assertTrue(app.ping(f"http://127.0.0.1:{port}/locked")["up"])
            self.assertFalse(app.ping(f"http://127.0.0.1:{port}/broken")["up"])
            self.assertFalse(app.ping(f"http://127.0.0.1:{free_port()}/")["up"])
        finally:
            srv.shutdown()

    def test_catalogue_is_consistent(self):
        cat = app.apps_catalogue()
        groups = {g["id"] for g in cat["groups"]}
        ids = [a["id"] for a in cat["apps"]]
        self.assertEqual(len(ids), len(set(ids)))
        for a in cat["apps"]:
            self.assertIn(a["group"], groups, a["id"])
            self.assertTrue(os.path.isfile(os.path.join(app.HERE, "..", "web", "public", a["icon"].lstrip("/"))), a["icon"])




class AgentsProxy(Base):
    """The Agents page proxy: CSRF guard, missing configuration, forwarding the signed-in user."""

    def post(self, path, body, headers):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(), method="POST",
                                     headers={"X-Authentik-Username": "alice", **headers})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def test_csrf_guard_and_not_configured(self):
        ok = {"X-Requested-With": "dashboard", "Content-Type": "application/json"}
        self.assertEqual(self.post("/api/agents/messages", {"text": "x"}, {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.post("/api/agents/messages", {"text": "x"}, {"X-Requested-With": "dashboard",
                                                                         "Content-Type": "text/plain"})[0], 403)
        saved = app.AGENTS_TOKEN
        app.AGENTS_TOKEN = ""
        try:
            self.assertEqual(self.post("/api/agents/messages", {"text": "x"}, ok)[0], 503)
        finally:
            app.AGENTS_TOKEN = saved

    def test_forwards_user_and_token(self):
        seen = {}

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                seen.update(path=self.path, user=self.headers.get("X-Agents-User"), token=self.headers.get("X-Agents-Token"),
                            body=self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200)
                self.send_header("Content-Length", "11")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        port = free_port()
        srv = http.server.HTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        saved = (app.AGENTS_URL, app.AGENTS_TOKEN)
        app.AGENTS_URL, app.AGENTS_TOKEN = f"http://127.0.0.1:{port}", "t0k"
        try:
            code, _ = self.post("/api/agents/tasks/7/messages", {"text": "go"},
                                {"X-Requested-With": "dashboard", "Content-Type": "application/json"})
            self.assertEqual(code, 200)
            self.assertEqual((seen["path"], seen["user"], seen["token"]), ("/api/tasks/7/messages", "alice", "t0k"))
            self.assertEqual(json.loads(seen["body"]), {"text": "go"})
            self.assertEqual(self.post("/api/agents/tasks/x/messages", {}, {"X-Requested-With": "dashboard",
                                                                            "Content-Type": "application/json"})[0], 404)
        finally:
            app.AGENTS_URL, app.AGENTS_TOKEN = saved
            srv.shutdown()


class DoctorProxy(Base):
    """基础设施 → 巡检: admins only; approve/reject need admin mode, the operator comes from Authentik and only
    the action hash passes on."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self):
                n = int(self.headers.get("Content-Length") or 0)
                DoctorProxy.seen.append({"method": self.command, "path": self.path, "token": self.headers.get("X-Agents-Token"),
                                         "user": self.headers.get("X-Agents-User"),
                                         "body": json.loads(self.rfile.read(n)) if n else None})
                out = b'{"ok":true,"open":[],"recent":[],"approvals":[]}'
                self.send_response(200)
                self.send_header("Content-Type", "text/html")  # must not pass through
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = answer

        cls.hub_port = free_port()
        cls.hub = http.server.HTTPServer(("127.0.0.1", cls.hub_port), H)
        threading.Thread(target=cls.hub.serve_forever, daemon=True).start()
        cls.saved = (app.AGENTS_URL, app.AGENTS_TOKEN, app.ADMIN_GATE)
        app.AGENTS_URL, app.AGENTS_TOKEN = f"http://127.0.0.1:{cls.hub_port}", "hub-tok"

    @classmethod
    def tearDownClass(cls):
        app.AGENTS_URL, app.AGENTS_TOKEN, app.ADMIN_GATE = cls.saved
        cls.hub.shutdown()
        super().tearDownClass()

    def setUp(self):
        DoctorProxy.seen.clear()

    def req(self, method, path, body=None, groups="homelab-admins"):
        h = {"X-Authentik-Username": "alice", "X-Authentik-Groups": groups}
        if method == "POST":
            h |= {"X-Requested-With": "dashboard", "Content-Type": "application/json"}
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                   data=json.dumps(body).encode() if body is not None else None, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.headers.get("Content-Type"), json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as err:
            return err.code, err.headers.get("Content-Type"), json.loads(err.read() or b"null")

    def test_view_admins_only(self):
        self.assertEqual(self.req("GET", "/api/doctor", groups="users")[0], 403)
        self.assertEqual(DoctorProxy.seen, [])
        app.ADMIN_GATE = True  # reading needs only the group
        code, ctype, body = self.req("GET", "/api/doctor")
        self.assertEqual((code, ctype, body["open"]), (200, "application/json", []))
        self.assertEqual(DoctorProxy.seen[-1] | {"body": None},
                         {"method": "GET", "path": "/api/doctor", "token": "hub-tok", "user": "alice", "body": None})

    def test_decisions_need_admin_mode(self):
        app.ADMIN_GATE = True
        code, _, body = self.req("POST", "/api/doctor/approvals/3/approve", {"hash": "a" * 64})
        self.assertEqual((code, body.get("admin")), (403, True))
        self.assertEqual(self.req("POST", "/api/doctor/approvals/3/approve", {"hash": "a" * 64}, groups="users")[0], 403)
        self.assertEqual(DoctorProxy.seen, [])

    def test_decisions_forward_operator_and_hash_only(self):
        app.ADMIN_GATE = False
        code, _, _ = self.req("POST", "/api/doctor/approvals/3/approve", {"hash": "a" * 64, "operator": "mallory", "x": 1})
        self.assertEqual(code, 200)
        self.assertEqual(DoctorProxy.seen[-1]["path"], "/api/doctor/approvals/3/approve")
        self.assertEqual(DoctorProxy.seen[-1]["body"], {"operator": "alice", "hash": "a" * 64})
        self.assertEqual(self.req("POST", "/api/doctor/approvals/4/reject", {"operator": "mallory"})[0], 200)
        self.assertEqual(DoctorProxy.seen[-1]["body"], {"operator": "alice"})
        n = len(DoctorProxy.seen)
        for path, body in (("/api/doctor/approvals/3/approve", {}), ("/api/doctor/approvals/3/approve", {"hash": "x"}),
                           ("/api/doctor/approvals/3/approve", [])):
            self.assertEqual(self.req("POST", path, body)[0], 400, body)
        for path in ("/api/doctor/approvals/x/approve", "/api/doctor/approvals/3/delete", "/api/doctor/approvals/3/approve/x"):
            self.assertEqual(self.req("POST", path, {"hash": "a" * 64})[0], 404, path)
        self.assertEqual(len(DoctorProxy.seen), n)


class ContextProxy(Base):
    """AI page 上下文 card: admins only, only known paths and query keys, actor from Authentik."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.seen = []

        class C(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self):
                n = int(self.headers.get("Content-Length") or 0)
                ContextProxy.seen.append({"method": self.command, "path": self.path, "token": self.headers.get("X-Ctx-Token"),
                                          "body": json.loads(self.rfile.read(n)) if n else None})
                out = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "text/html")  # must not pass through
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = do_DELETE = answer

        port = free_port()
        cls.ctx = http.server.HTTPServer(("127.0.0.1", port), C)
        threading.Thread(target=cls.ctx.serve_forever, daemon=True).start()
        cls.saved = (app.CONTEXT_URL, app.CONTEXT_TOKEN)
        app.CONTEXT_URL, app.CONTEXT_TOKEN = f"http://127.0.0.1:{port}", "ctx-tok"

    @classmethod
    def tearDownClass(cls):
        app.CONTEXT_URL, app.CONTEXT_TOKEN = cls.saved
        cls.ctx.shutdown()
        super().tearDownClass()

    def req(self, method, path, body=None, groups="homelab-admins"):
        h = {"X-Authentik-Username": "alice", "X-Authentik-Groups": groups}
        if method == "POST":
            h |= {"X-Requested-With": "dashboard", "Content-Type": "application/json"}
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                   data=None if body is None else json.dumps(body).encode(), headers=h)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.headers.get("Content-Type"), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers.get("Content-Type"), err.read()

    def test_admins_only(self):
        ContextProxy.seen.clear()
        self.assertEqual(self.req("GET", "/api/context/items", groups="users")[0], 403)
        self.assertEqual(self.req("POST", "/api/context/items/3/ops", {"action": "delete"}, groups="users")[0], 403)
        self.assertEqual(ContextProxy.seen, [])

    def test_get_forwarding(self):
        ContextProxy.seen.clear()
        code, ctype, _ = self.req("GET", "/api/context/search?q=%E4%B8%AD&k=5&evil=1&host=mbp")
        self.assertEqual((code, ctype), (200, "application/json"))
        s = ContextProxy.seen[-1]
        self.assertEqual(s["token"], "ctx-tok")
        self.assertTrue(s["path"].startswith("/api/admin/search?"))
        self.assertNotIn("evil", s["path"])
        for bad in ("/api/context/items/x", "/api/context/../admin/items", "/api/context/ops/1"):
            self.assertEqual(self.req("GET", bad)[0], 404, bad)

    def test_writes_need_admin_mode(self):
        saved = app.ADMIN_GATE
        app.ADMIN_GATE = True
        try:
            code, _, body = self.req("POST", "/api/context/items/7/ops", {"action": "delete"})
            self.assertEqual(code, 403)
            self.assertIn("admin", json.loads(body))
            self.assertEqual(self.req("GET", "/api/context/items")[0], 200)  # reading needs only the group
        finally:
            app.ADMIN_GATE = saved

    def test_post_sets_actor_and_cancel(self):
        ContextProxy.seen.clear()
        saved = app.ADMIN_GATE
        app.ADMIN_GATE = False
        self.addCleanup(setattr, app, "ADMIN_GATE", saved)
        code, _, _ = self.req("POST", "/api/context/items/7/ops", {"action": "update", "content": "x" * 100_000,
                                                                  "base_sha": "s", "actor": "mallory", "extra": 1})
        self.assertEqual(code, 200)
        s = ContextProxy.seen[-1]
        self.assertEqual((s["method"], s["path"]), ("POST", "/api/admin/items/7/ops"))
        self.assertEqual(s["body"]["actor"], "alice")
        self.assertNotIn("extra", s["body"])
        self.assertEqual(self.req("POST", "/api/context/ops/9/cancel", {})[0], 200)
        self.assertEqual(ContextProxy.seen[-1]["method"], "POST")
        self.assertEqual(ContextProxy.seen[-1]["path"], "/api/admin/ops/9/cancel")
        self.assertEqual(ContextProxy.seen[-1]["body"], {"actor": "alice"})

    def test_ask_admins_only_read_only(self):
        ContextProxy.seen.clear()
        self.assertEqual(self.req("POST", "/api/context/ask", {"question": "转笔记"}, groups="users")[0], 403)
        self.assertEqual(ContextProxy.seen, [])
        saved = app.ADMIN_GATE
        app.ADMIN_GATE = True  # admin mode is on and not unlocked: asking still works (it changes nothing)
        self.addCleanup(setattr, app, "ADMIN_GATE", saved)
        code, ctype, _ = self.req("POST", "/api/context/ask", {"question": "把 B 站课程转成中文笔记", "actor": "mallory",
                                                               "model": "x"})
        self.assertEqual((code, ctype), (200, "application/json"))
        s = ContextProxy.seen[-1]
        self.assertEqual((s["method"], s["path"], s["token"]), ("POST", "/api/admin/ask", "ctx-tok"))
        self.assertEqual(s["body"], {"question": "把 B 站课程转成中文笔记", "actor": "alice"})
        for bad in ({"question": ""}, {"question": "x" * 2001}, {"question": 3}, []):
            self.assertEqual(self.req("POST", "/api/context/ask", bad)[0], 400, bad)
        self.assertEqual(len(ContextProxy.seen), 1)

    def test_ask_needs_same_origin_header(self):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/context/ask", method="POST",
                                   data=b'{"question":"q"}', headers={"X-Authentik-Username": "alice",
                                                                      "X-Authentik-Groups": "homelab-admins",
                                                                      "Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(r, timeout=5)
        self.assertEqual(cm.exception.code, 403)

    def test_ask_timeout_is_long(self):
        with mock.patch.object(app, "context_call", return_value=(200, b"{}")) as cc:
            self.req("POST", "/api/context/ask", {"question": "q"})
        self.assertEqual(cc.call_args.kwargs.get("timeout"), 90)

    def test_not_configured(self):
        saved = app.CONTEXT_TOKEN
        app.CONTEXT_TOKEN = ""
        try:
            self.assertEqual(self.req("GET", "/api/context/stats")[0], 503)
        finally:
            app.CONTEXT_TOKEN = saved


class FilesProxy(Base):
    """文件 page writes: admin group, CSRF header, streamed upload, user forwarding, live events."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        seen = cls.seen = {}

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def reply(self, code, body):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                seen.update(method="POST", path=self.path, user=self.headers.get("X-Filehub-User"),
                            body=self.rfile.read(int(self.headers["Content-Length"])))
                self.reply(409, b'{"ok":false,"conflicts":["a"]}')

            def do_PUT(self):
                if "slow" in self.path:  # reads until the body ends; records how long that took
                    t, n = time.monotonic(), int(self.headers["Content-Length"])
                    got = 0
                    while got < n:
                        b = self.rfile.read(min(65536, n - got))
                        if not b:
                            break
                        got += len(b)
                    seen.update(slow_got=got, slow_secs=time.monotonic() - t)
                    self.close_connection = True
                    return
                if "refuse" in self.path:  # answers early without reading the body, like filehub on a refusal
                    self.close_connection = True
                    return self.reply(409, b'{"ok":false,"conflicts":["big.bin"]}')
                seen.update(method="PUT", path=self.path, user=self.headers.get("X-Filehub-User"),
                            body=self.rfile.read(int(self.headers["Content-Length"])))
                self.reply(200, b'{"ok":true}')

            def do_GET(self):  # /events: one event, a pause, then a second one
                if self.path.startswith("/zip?"):  # a batch download: chunked; "cut" stops before the last chunk
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    self.wfile.write(b"3\r\nPK1\r\n")
                    if "cut" not in self.path:
                        self.wfile.write(b"2\r\nPK\r\n0\r\n\r\n")
                    self.close_connection = True
                    return
                if self.path.startswith("/file?"):  # a note, with its version for the editor's if_match
                    self.send_response(200)
                    self.send_header("ETag", '"123-2"')
                    self.send_header("Content-Type", "text/markdown")
                    self.send_header("Content-Length", "2")
                    self.end_headers()
                    return self.wfile.write(b"v1")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(b"event: jobs\ndata: 1\n\n")
                self.wfile.flush()
                time.sleep(1.5)
                self.wfile.write(b"event: jobs\ndata: 2\n\n")
                self.close_connection = True

        port = free_port()
        cls.fh = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=cls.fh.serve_forever, daemon=True).start()
        cls.saved = app.FILEHUB
        app.FILEHUB = f"http://127.0.0.1:{port}"

    @classmethod
    def tearDownClass(cls):
        app.FILEHUB = cls.saved
        cls.fh.shutdown()
        super().tearDownClass()

    def req(self, method, path, body, headers, groups="homelab-admins"):
        h = {"X-Authentik-Username": "alice", "X-Authentik-Groups": groups, **headers}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def test_writes(self):
        ok = {"X-Requested-With": "dashboard", "Content-Type": "application/json"}
        body = json.dumps({"op": "copy"}).encode()
        self.assertEqual(self.req("POST", "/api/files/transfer", body, ok, groups="users")[0], 403)
        self.assertEqual(self.req("POST", "/api/files/transfer", body, {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.req("POST", "/api/files/nope", body, ok)[0], 404)
        code, out = self.req("POST", "/api/files/transfer", body, ok)
        self.assertEqual((code, json.loads(out)["conflicts"]), (409, ["a"]))  # filehub's answer, as is
        self.assertEqual((self.seen["path"], self.seen["user"], self.seen["body"]), ("/transfer", "alice", body))

    def test_zip_download_passes_chunks_and_a_cut(self):
        """A batch download has no length: the proxy re-chunks it and ends it only when filehub did."""
        self.assertEqual(self.req("GET", "/api/files/zip?t=good", None, {}), (200, b"PK1PK"))
        self.assertEqual(self.req("GET", "/api/files/zip?t=good", None, {}, groups="users")[0], 403)
        with self.assertRaises(http.client.IncompleteRead):  # the browser sees a failed download
            self.req("GET", "/api/files/zip?t=cut", None, {})

    def test_obsidian_open(self):
        ok = {"X-Requested-With": "dashboard", "Content-Type": "application/json"}
        seen = {}

        class O(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = b'{"ok": true, "file": "x"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), O)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        saved, app.OBSIDIAN_OPEN_URL = app.OBSIDIAN_OPEN_URL, f"http://127.0.0.1:{srv.server_address[1]}/open"
        try:
            call = lambda body, h=ok, groups="homelab-admins": self.req("POST", "/api/obsidian/open", json.dumps(body).encode(), h, groups)
            self.assertEqual(call({"p": "AI/a.md"}, groups="users")[0], 403)          # not an admin
            self.assertEqual(call({"p": "AI/a.md"}, h={"Content-Type": "application/json"})[0], 403)  # no CSRF header
            self.assertEqual(call({"p": ""})[0], 400)
            self.assertEqual(call({"p": 5})[0], 400)
            self.assertEqual(call({"p": ".ssh/id_rsa"})[0], 403)                      # filehub's credential rule
            self.assertEqual(call({"p": "notes/.env"})[0], 403)
            self.assertNotIn("body", seen)                                             # none of these reached Obsidian
            code, out = call({"p": "/Demo/Example.md"})
            self.assertEqual((code, json.loads(out)["ok"]), (200, True))
            self.assertEqual(seen["body"], {"file": "Demo/Example.md"})
            srv.shutdown()
            srv.server_close()
            self.assertEqual(call({"p": "AI/a.md"})[0], 502)                         # Obsidian unreachable
        finally:
            app.OBSIDIAN_OPEN_URL = saved

    def test_obsidian_health(self):
        answer = {}

        class O(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                answer["path"] = self.path
                out = answer["body"]
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), O)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        saved, app.OBSIDIAN_HEALTH_URL = app.OBSIDIAN_HEALTH_URL, f"http://127.0.0.1:{srv.server_address[1]}/healthz"
        try:
            get = lambda groups="homelab-admins": self.req("GET", "/api/obsidian/health", None, {}, groups)
            answer["body"] = b'{"ok": true, "web": true, "selkies": true, "display": true, "app": true, "x": "<b>"}'
            self.assertEqual(get(groups="users")[0], 403)                             # not an admin
            self.assertNotIn("path", answer)
            code, out = get()
            self.assertEqual((code, json.loads(out)), (200, {"ok": True, "web": True, "selkies": True, "display": True, "app": True}))
            self.assertEqual(answer["path"], "/healthz")
            # Any part down -> not ok, even if the helper said ok; only booleans pass through.
            answer["body"] = b'{"ok": true, "web": true, "selkies": true, "display": false, "app": "yes"}'
            self.assertEqual(json.loads(get()[1]), {"ok": False, "web": True, "selkies": True, "display": False, "app": False})
            answer["body"] = b'{"ok": true}'                                           # older helper: only ok
            self.assertEqual(json.loads(get()[1]), {"ok": True})
            answer["body"] = b'not json'
            self.assertEqual(json.loads(get()[1])["ok"], False)
            srv.shutdown()
            srv.server_close()
            code, out = get()                                                          # helper unreachable
            self.assertEqual((code, json.loads(out)["ok"]), (200, False))
        finally:
            app.OBSIDIAN_HEALTH_URL = saved

    def test_upload(self):
        data = os.urandom(700_000)
        # Refused before the body is read (small bodies: a large unread one resets the connection).
        self.assertEqual(self.req("PUT", "/api/files/upload?s=a&p=&name=x.bin", b"x", {})[0], 403)  # no CSRF header
        self.assertEqual(self.req("PUT", "/api/files/upload?s=a", b"x", {"X-Requested-With": "dashboard"}, groups="")[0], 403)
        code, _ = self.req("PUT", "/api/files/upload?s=a&p=&name=x.bin", data, {"X-Requested-With": "dashboard"})
        self.assertEqual(code, 200)
        self.assertEqual((self.seen["method"], self.seen["path"], self.seen["body"]), ("PUT", "/upload?s=a&p=&name=x.bin", data))

    def test_note_version_round_trip(self):
        """The Obsidian notes editor: /file's ETag reaches the page, and its if_match reaches filehub."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/files/file?s=nas-obsidian&p=a.md",
                                     headers={"X-Authentik-Username": "alice", "X-Authentik-Groups": "homelab-admins"})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual((r.read(), r.headers["ETag"]), (b"v1", '"123-2"'))
        q = "/api/files/upload?s=nas-obsidian&p=&name=a.md&overwrite=1&if_match=123-2"
        self.assertEqual(self.req("PUT", q, b"v2", {"X-Requested-With": "dashboard"})[0], 200)
        self.assertEqual(self.seen["path"], q[len("/api/files"):])

    def test_early_answer_is_relayed(self):
        code, out = self.req("PUT", "/api/files/upload?refuse=1", os.urandom(5 << 20), {"X-Requested-With": "dashboard"})
        self.assertEqual((code, json.loads(out)["conflicts"]), (409, ["big.bin"]))

    def test_browser_gone_mid_upload(self):
        """QA #6: the browser disconnects mid-upload -> filehub's connection is closed at once."""
        import socket as so
        c = so.create_connection(("127.0.0.1", self.port))
        c.sendall(b"PUT /api/files/upload?slow=1 HTTP/1.1\r\nHost: x\r\nX-Authentik-Username: a\r\n"
                  b"X-Authentik-Groups: homelab-admins\r\nX-Requested-With: dashboard\r\nContent-Length: 10000000\r\n\r\n")
        c.sendall(b"x" * 300_000)
        time.sleep(0.3)
        c.close()
        for _ in range(50):
            if "slow_secs" in self.seen:
                break
            time.sleep(0.1)
        self.assertIn("slow_secs", self.seen)
        self.assertLess(self.seen["slow_got"], 10_000_000)

    def test_events_are_not_buffered(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/files/events",
                                     headers={"X-Authentik-Username": "alice", "X-Authentik-Groups": "homelab-admins"})
        start = time.monotonic()
        with urllib.request.urlopen(req, timeout=5) as r:
            first = r.read1(100)
            self.assertIn(b"data: 1", first)
            self.assertLess(time.monotonic() - start, 1.2)  # arrived before the second event was written


class MediaProxy(Base):
    """文件 page fallback for videos the browser cannot decode: Jellyfin item lookup + HLS proxy."""
    ITEM = "00000000000000000000000000000042"
    KEY = "sekrit-key-123"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        seen = cls.seen = []
        item = cls.ITEM

        class J(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def reply(self, body, ctype="application/json", code=200):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                seen.append((self.path, self.headers.get("Authorization")))
                path, _, q = self.path.partition("?")
                qs = urllib.parse.parse_qs(q)
                if path == "/Items" and "searchTerm" in qs:
                    term = qs["searchTerm"][0]
                    hits = {"a": [{"Id": "1" * 32, "Path": "/media/videos/x/a.mp4.bak"},   # near misses
                                  {"Id": "2" * 32, "Path": "/media/other/a.mp4"},
                                  {"Id": item, "Path": "/media/videos/x/a.mp4"}]}.get(term, [])
                    return self.reply({"Items": hits})
                if path == "/Library/VirtualFolders":
                    return self.reply([{"Name": "视频", "Locations": ["/media/videos"], "ItemId": "f" * 32}])
                if path == "/Items" and "ParentId" in qs:
                    kids = {"f" * 32: [{"Id": "e" * 32, "IsFolder": True, "Path": "/media/videos/deep"},
                                       {"Id": "d" * 32, "IsFolder": True, "Path": "/media/videos/dee"}],
                            "e" * 32: [{"Id": "c" * 32, "IsFolder": False, "Path": "/media/videos/deep/b.mkv"}]}
                    return self.reply({"Items": kids.get(qs["ParentId"][0], [])})
                if path == f"/Videos/{item}/master.m3u8":
                    return self.reply(("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n"
                                       f"main.m3u8?MediaSourceId={item}&api_key={MediaProxy.KEY}&PlaySessionId=p1\n").encode(),
                                      "application/vnd.apple.mpegurl")
                if path == f"/Videos/{item}/main.m3u8":
                    return self.reply(("#EXTM3U\n#EXT-X-MAP:URI=\"hls1/main/-1.mp4?ApiKey=" + MediaProxy.KEY + "\"\n"
                                       "#EXTINF:3.0,\n"
                                       f"hls1/main/0.ts?runtimeTicks=0&API_KEY={MediaProxy.KEY}\n"
                                       "#EXTINF:3.0,\n"
                                       f"http://jellyfin:8096/Videos/{item}/hls1/main/1.ts?a=1\n").encode(),
                                      "application/vnd.apple.mpegurl")
                if path == "/Videos/" + "a" * 32 + "/main.m3u8":  # a playlist pointing outside the item
                    return self.reply(b"#EXTM3U\n/System/Info?x=1\n", "application/vnd.apple.mpegurl")
                if path == f"/Videos/{item}/hls1/main/0.ts":
                    return self.reply(b"\x47" * 500_000, "video/mp2t")
                return self.reply({"error": "nope"}, code=404)

        cls.jf = http.server.ThreadingHTTPServer(("127.0.0.1", 0), J)
        threading.Thread(target=cls.jf.serve_forever, daemon=True).start()
        cls.saved_url = app.integrations.URL["jellyfin"]
        cls.saved_key = os.environ.get("JELLYFIN_API_KEY")
        app.integrations.URL["jellyfin"] = f"http://127.0.0.1:{cls.jf.server_address[1]}"
        os.environ["JELLYFIN_API_KEY"] = cls.KEY

    @classmethod
    def tearDownClass(cls):
        app.integrations.URL["jellyfin"] = cls.saved_url
        if cls.saved_key is None:
            os.environ.pop("JELLYFIN_API_KEY", None)
        else:
            os.environ["JELLYFIN_API_KEY"] = cls.saved_key
        cls.jf.shutdown()
        super().tearDownClass()

    def call(self, path, groups="homelab-admins"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                     headers={"X-Authentik-Username": "alice", "X-Authentik-Groups": groups})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def item(self, s, p, groups="homelab-admins"):
        code, _, body = self.call("/api/media/item?" + urllib.parse.urlencode({"s": s, "p": p}), groups)
        return code, json.loads(body)

    def test_item_lookup(self):
        self.assertEqual(self.item("nas-media", "videos/x/a.mp4", groups="users")[0], 403)   # not an admin
        self.assertEqual(self.item("nas-home", "videos/x/a.mp4")[0], 404)                     # not a Jellyfin storage
        self.assertEqual(self.item("nas-media", ".ssh/a.mp4")[0], 403)                        # credential path
        self.assertEqual(self.item("nas-media", "videos/../x/a.mp4")[0], 400)
        self.assertEqual(self.item("nas-media", "")[0], 400)
        n = len(self.seen)
        self.assertEqual(self.item("nas-media", "/videos/x/a.mp4"), (200, {"ok": True, "id": self.ITEM}))  # exact Path only
        self.assertEqual(self.seen[n][1], f'MediaBrowser Token="{self.KEY}"')
        self.assertEqual(self.item("nas-media", "videos/deep/b.mkv"), (200, {"ok": True, "id": "c" * 32}))  # search missed: walked
        code, out = self.item("nas-media", "videos/deep/zz.mkv")
        self.assertEqual((code, out["ok"]), (404, False))
        self.assertIn("Jellyfin", out["error"])
        self.assertEqual(self.item("nas-media", "music/a.mp3")[0], 404)                       # in no library

    def test_hls_playlists_are_rewritten_without_the_key(self):
        base = f"/api/media/hls/{self.ITEM}/"
        self.assertEqual(self.call(base + "master.m3u8", groups="users")[0], 403)
        code, h, body = self.call(base + "master.m3u8")
        self.assertEqual((code, h["Content-Type"], h["Cache-Control"]), (200, "application/vnd.apple.mpegurl", "no-store"))
        text = body.decode()
        self.assertNotIn(self.KEY, text)
        self.assertNotIn("api_key", text.lower())
        self.assertIn("main.m3u8?MediaSourceId=" + self.ITEM + "&PlaySessionId=p1", text)
        up_path = self.seen[-1][0]  # the proxy chose the transcode parameters, not the browser
        self.assertIn("VideoCodec=h264", up_path)
        self.assertIn("PlaySessionId=", up_path)
        _, _, body = self.call(base + "main.m3u8?MediaSourceId=x&api_key=leak")
        self.assertNotIn("api_key", self.seen[-1][0])  # a key from the browser is not passed on either
        text = body.decode()
        self.assertNotIn(self.KEY, text)
        self.assertIn('#EXT-X-MAP:URI="hls1/main/-1.mp4"', text)
        self.assertIn("\nhls1/main/0.ts?runtimeTicks=0\n", text)
        self.assertIn("\nhls1/main/1.ts?a=1\n", text)  # absolute URL made relative to the proxy
        self.assertNotIn("jellyfin:8096", text)
        code, _, _ = self.call("/api/media/hls/" + "a" * 32 + "/main.m3u8")
        self.assertEqual(code, 502)  # a playlist pointing outside the item is not passed on

    def test_hls_segments_stream(self):
        code, h, body = self.call(f"/api/media/hls/{self.ITEM}/hls1/main/0.ts?runtimeTicks=0")
        self.assertEqual((code, h["Content-Type"], len(body)), (200, "video/mp2t", 500_000))
        self.assertEqual(self.seen[-1], (f"/Videos/{self.ITEM}/hls1/main/0.ts?runtimeTicks=0", f'MediaBrowser Token="{self.KEY}"'))

    def test_hls_allow_list(self):
        n = len(self.seen)
        for bad in (f"{self.ITEM}/../../System/Info", f"{self.ITEM}/hls1/main/../../../Items",
                    f"{self.ITEM}/stream.mp4", f"{self.ITEM}/Subtitles/1/0/Stream.vtt", f"{self.ITEM}/master.m3u8/x",
                    f"{self.ITEM}/hls1/main/0.ts/..", "not-an-id/master.m3u8", f"{self.ITEM}x/master.m3u8",
                    f"{self.ITEM}/hls1/../main/0.ts", f"{self.ITEM}/%2e%2e/System/Info", f"{self.ITEM}"):
            self.assertEqual(self.call("/api/media/hls/" + bad)[0], 404, bad)
        self.assertEqual(len(self.seen), n)  # none of them reached Jellyfin
        self.assertIsNone(app.media_rel("/System/Info", self.ITEM))
        self.assertIsNone(app.media_rel(f"/Videos/{'1' * 32}/main.m3u8", self.ITEM))
        self.assertIsNone(app.media_rel("hls1/main/../../x.ts", self.ITEM))


class AdminMode(Base):
    """Financial pages need admin mode: an admin (FILES_GROUP) unlocks it with ADMIN_PASSWORD."""

    def setUp(self):
        self.saved = (app.ADMIN_PASSWORD, app.ADMIN_GATE, app.ADMIN_SESSION_KEY)
        app.ADMIN_PASSWORD, app.ADMIN_GATE, app.ADMIN_SESSION_KEY = "pw-for-tests", True, b"k" * 32
        app._ADMIN_FAILS.clear()

    def tearDown(self):
        app.ADMIN_PASSWORD, app.ADMIN_GATE, app.ADMIN_SESSION_KEY = self.saved

    def req(self, method, path, body=None, groups="homelab-admins", cookie=None, user="alice"):
        h = {"X-Authentik-Username": user, "X-Authentik-Groups": groups}
        if method == "POST":
            h |= {"X-Requested-With": "dashboard", "Content-Type": "application/json"}
        if cookie:
            h["Cookie"] = cookie
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.headers, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as err:
            return err.code, err.headers, json.loads(err.read() or b"null")

    def unlock(self, pw, **kw):
        return self.req("POST", "/api/admin/unlock", json.dumps({"password": pw}).encode(), **kw)

    def cookie_of(self, headers):
        c = headers.get("Set-Cookie")
        self.assertIn("HttpOnly", c)
        self.assertIn("SameSite=Strict", c)
        self.assertIn("Path=/api", c)
        return c.split(";")[0]

    def test_manju_needs_the_group_not_the_password(self):
        with mock.patch.dict(app.TOPICS, {"manju": (10, lambda: {"ok": True})}):
            self.assertEqual(self.req("GET", "/api/topic/manju")[0], 200)  # admin mode still locked
            self.assertEqual(self.req("GET", "/api/topic/manju", groups="users")[0], 404)

    def test_locked_by_default(self):
        code, _, st = self.req("GET", "/api/admin")
        self.assertEqual(code, 200)
        self.assertEqual((st["gate"], st["eligible"], st["unlocked"]), (True, True, False))
        self.assertEqual(self.req("GET", "/api/topic/cards")[0], 404)
        self.assertEqual(self.req("GET", "/api/cards/month/2026-11")[0], 403)
        self.assertEqual(self.req("POST", "/api/cards/usage", b"{}")[0], 403)
        self.assertEqual(self.req("GET", "/api/cards/spend-advice")[0], 403)  # 消费建议: same gate
        self.assertEqual(self.req("GET", "/api/topic/stocks")[0], 404)  # 股票: same gate as 信用卡
        for t in ("code_admin", "codesum_admin", "contrib_admin"):  # Financial Brain's repository
            self.assertEqual(self.req("GET", f"/api/topic/{t}")[0], 404, t)

    def test_wrong_password_then_right_one(self):
        code, h, out = self.unlock("nope")
        self.assertEqual(code, 401)
        self.assertIsNone(h.get("Set-Cookie"))
        code, h, out = self.unlock("pw-for-tests")
        self.assertEqual(code, 200)
        self.assertTrue(out["unlocked"])
        cookie = self.cookie_of(h)
        st = self.req("GET", "/api/admin", cookie=cookie)[2]
        self.assertTrue(st["unlocked"])
        self.assertGreater(st["until"], time.time() + 3600)
        # Past the gate: the month endpoint now reaches its own checks.
        self.assertEqual(self.req("GET", "/api/cards/month/bad", cookie=cookie)[0], 400)
        # Lock clears the cookie.
        code, h, _ = self.req("POST", "/api/admin/lock", b"{}", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertIn("Max-Age=0", h.get("Set-Cookie"))

    def test_cookie_is_bound_to_user_and_signature(self):
        _, h, _ = self.unlock("pw-for-tests")
        cookie = self.cookie_of(h)
        self.assertFalse(self.req("GET", "/api/admin", cookie=cookie, user="bob")[2]["unlocked"])
        exp, _, sig = cookie.partition("=")[2].partition(".")
        forged = f"{app.ADMIN_COOKIE}={int(exp) + 1}.{sig}"
        self.assertFalse(self.req("GET", "/api/admin", cookie=forged)[2]["unlocked"])
        far = int(time.time()) + 10 * app.ADMIN_TTL
        self.assertFalse(self.req("GET", "/api/admin", cookie=f"{app.ADMIN_COOKIE}={app.admin_token('alice', far)}")[2]["unlocked"])
        old = int(time.time()) - 1
        self.assertFalse(self.req("GET", "/api/admin", cookie=f"{app.ADMIN_COOKIE}={app.admin_token('alice', old)}")[2]["unlocked"])

    def test_non_admins_cannot_unlock_or_see(self):
        self.assertEqual(self.unlock("pw-for-tests", groups="users")[0], 403)
        _, h, _ = self.unlock("pw-for-tests")
        cookie = self.cookie_of(h)
        # Leaving the admin group takes the financial pages away even with a valid cookie.
        self.assertFalse(self.req("GET", "/api/admin", groups="users", cookie=cookie)[2]["unlocked"])
        self.assertEqual(self.req("GET", "/api/topic/cards", groups="users", cookie=cookie)[0], 404)
        self.assertEqual(self.req("GET", "/api/topic/stocks", groups="users", cookie=cookie)[0], 404)

    def test_too_many_wrong_passwords(self):
        for _ in range(app.ADMIN_TRIES):
            self.assertEqual(self.unlock("nope")[0], 401)
        self.assertEqual(self.unlock("pw-for-tests")[0], 429)
        self.assertEqual(self.unlock("pw-for-tests", user="carol")[0], 200)

    def test_parallel_guesses_share_the_limit(self):
        import concurrent.futures as cf
        with cf.ThreadPoolExecutor(20) as pool:
            codes = list(pool.map(lambda i: self.unlock(f"guess{i}")[0], range(20)))
        self.assertEqual(codes.count(401), app.ADMIN_TRIES)
        self.assertEqual(codes.count(429), 20 - app.ADMIN_TRIES)

    def test_bad_bodies_and_csrf(self):
        self.assertEqual(self.req("POST", "/api/admin/unlock", b"[1]")[0], 400)
        self.assertEqual(self.req("POST", "/api/admin/unlock", b'{"password": 5}')[0], 400)
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/admin/unlock", data=b'{"password":"pw-for-tests"}',
                                     headers={"X-Authentik-Username": "alice", "X-Authentik-Groups": "homelab-admins",
                                              "Content-Type": "text/plain"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(e.exception.code, 403)

    def test_not_configured(self):
        app.ADMIN_PASSWORD = ""
        self.assertEqual(self.unlock("")[0], 503)
        self.assertFalse(self.req("GET", "/api/admin")[2]["configured"])

    def test_missing_session_key_stays_locked(self):
        _, h, _ = self.unlock("pw-for-tests")
        cookie = self.cookie_of(h)
        app.ADMIN_SESSION_KEY = b""
        self.assertEqual(self.unlock("pw-for-tests")[0], 503)
        st = self.req("GET", "/api/admin", cookie=cookie)[2]
        self.assertEqual((st["unlocked"], st["configured"]), (False, False))

    def test_gate_off_opens_the_financial_pages_to_admins(self):
        app.ADMIN_GATE = False
        st = self.req("GET", "/api/admin")[2]
        self.assertEqual((st["gate"], st["unlocked"]), (False, True))
        self.assertEqual(self.req("GET", "/api/cards/month/bad")[0], 400)
        self.assertEqual(self.req("GET", "/api/admin", groups="users")[2]["unlocked"], False)
        self.assertEqual(self.unlock("anything")[0], 200)

    def test_stream_leaves_cards_out_while_locked(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as c:
            c.sendall(b"GET /api/stream?topics=cards HTTP/1.1\r\nHost: x\r\nX-Authentik-Username: alice\r\n"
                      b"X-Authentik-Groups: homelab-admins\r\n\r\n")
            self.assertIn(b"400", c.recv(200))

    def test_stocks_admin_get_only(self):
        """股票 is one read-only topic: admins in admin mode get it, nothing can write through it."""
        import stocks
        saved, stocks.QUANT_API = stocks.QUANT_API, "http://127.0.0.1:9"  # upstream down: a clean ok:false
        try:
            _, h, _ = self.unlock("pw-for-tests")
            cookie = self.cookie_of(h)
            code, _, body = self.req("GET", "/api/topic/stocks", cookie=cookie)
            self.assertEqual(code, 200)
            self.assertFalse(body["ok"])
            for path in ("/api/topic/stocks", "/api/stocks", "/api/stocks/sync", "/api/stock/portfolio"):
                self.assertEqual(self.req("POST", path, b"{}", cookie=cookie)[0], 404, path)
            self.assertEqual(self.req("GET", "/api/stocks", cookie=cookie)[0], 404)
        finally:
            stocks.QUANT_API = saved
            app.sources.CACHE.data.pop("stocks", None)

    def test_cards_postings_have_no_write_path(self):
        """信用卡: the pending credits are read inside the topic; the dashboard offers no way to assign them."""
        _, h, _ = self.unlock("pw-for-tests")
        cookie = self.cookie_of(h)
        for path in ("/api/cards/postings", "/api/cards/postings/x/assign", "/api/cards/statement-imports"):
            self.assertEqual(self.req("POST", path, b"{}", cookie=cookie)[0], 404, path)
            self.assertEqual(self.req("GET", path, cookie=cookie)[0], 404, path)

    def test_stream_leaves_stocks_out_while_locked(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as c:
            c.sendall(b"GET /api/stream?topics=stocks HTTP/1.1\r\nHost: x\r\nX-Authentik-Username: alice\r\n"
                      b"X-Authentik-Groups: homelab-admins\r\n\r\n")
            self.assertIn(b"400", c.recv(200))


if __name__ == "__main__":
    unittest.main()


class FinanceRepos(unittest.TestCase):
    """The code, codesum and contrib topics leave Financial Brain (repos.FINANCE_REPOS) out; the admin twins keep it."""

    CODE = {"ok": True, "at": 1, "now": 1, "repos": [
        {"id": "homelab-dashboard", "label": "d", "commits": [], "chip": "ok", "tone": "ok", "manual": False},
        {"id": "mch-brain", "label": "Financial Brain", "commits": [], "chip": "ok", "tone": "ok", "manual": False}]}

    def test_code_and_codesum(self):
        with mock.patch.object(app, "load_code", lambda: self.CODE):
            pub = app.TOPICS["code"][1]()
            self.assertEqual([r["id"] for r in pub["repos"]], ["homelab-dashboard"])
            self.assertEqual(len(app.TOPICS["code_admin"][1]()["repos"]), 2)
            self.assertEqual([r["id"] for r in app.TOPICS["codesum"][1]()["repos"]], ["homelab-dashboard"])
            self.assertEqual(len(app.TOPICS["codesum_admin"][1]()["repos"]), 2)
            self.assertNotIn("Financial", json.dumps(app.TOPICS["codesum"][1]()))

    def test_contrib(self):
        body = {"ok": True, "at": 1, "tz": "UTC", "start": "2025-11-09", "today": "2026-11-08",
                "days": [{"d": "2026-11-07", "n": 3, "r": {"mch-brain": 2, "homelab-dashboard": 1}},
                         {"d": "2026-11-08", "n": 4, "r": {"mch-brain": 4}}],
                "hours": [1] * 24, "hours_public": [0] * 24, "errors": ["mch-brain: HTTPError"],
                "repos": [{"id": "homelab-dashboard", "label": "d"}, {"id": "mch-brain", "label": "Financial Brain"}]}
        with mock.patch.object(app.sources.CACHE, "get", lambda *a: body):
            pub = app.TOPICS["contrib"][1]()
            self.assertEqual(pub["days"], [{"d": "2026-11-07", "n": 1, "r": {"homelab-dashboard": 1}}])
            self.assertEqual(pub["hours"], [0] * 24)
            self.assertNotIn("mch-brain", json.dumps(pub))
            self.assertNotIn("hours_public", pub)
            full = app.TOPICS["contrib_admin"][1]()
            self.assertEqual(len(full["days"]), 2)
            self.assertEqual(full["hours"], [1] * 24)
