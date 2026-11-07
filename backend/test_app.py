"""Backend tests: auth, static serving, topics, the event stream and the health check. No network."""
import http.server
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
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
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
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

    def test_static_needs_auth(self):
        self.assertEqual(self.get("/favicon.svg", user=None)[0], 401)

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


if __name__ == "__main__":
    unittest.main()
