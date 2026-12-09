"""券商重新登录 (brokers.py and its routes): only links to brokers' own pages, admin mode only. No network."""
import http.server
import json
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import app
import brokers
from test_app import Base, free_port


class FakeBrokerSync(http.server.BaseHTTPRequestHandler):
    """broker-sync's login port: records each call, answers like it does."""
    seen = []
    answers = {}

    def log_message(self, *a):
        pass

    def answer(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        FakeBrokerSync.seen.append((self.command, self.path, body))
        code, out = FakeBrokerSync.answers.get(self.path, (404, {"ok": False, "error": "not_found"}))
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = answer


DEFAULT = {
    "/login/status": (200, {"snaptrade": {"configured": True, "connections": [{"broker": "fidelity", "disabled": True}]},
                            "robinhood": {"logged_in": True, "refresh_token": True, "mode": "redirect"},
                            "ibkr_flex": {"configured": True, "expires_on": "2027-10-05"}}),
    "/login/robinhood": (200, {"url": "https://robinhood.com/oauth?state=s", "mode": "redirect"}),
    "/login/snaptrade": (200, {"url": "https://app.snaptrade.com/p"}),
    "/login/robinhood/finish": (200, {"ok": True, "refresh_token": True}),
    "/wake": (200, {"ok": True, "providers": ["snaptrade"]}),
}


class WithFake(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        port = free_port()
        cls.fake = http.server.HTTPServer(("127.0.0.1", port), FakeBrokerSync)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        cls.saved = brokers.BROKER_SYNC
        brokers.BROKER_SYNC = f"http://127.0.0.1:{port}"

    @classmethod
    def tearDownClass(cls):
        brokers.BROKER_SYNC = cls.saved
        cls.fake.shutdown()
        cls.fake.server_close()
        super().tearDownClass()

    def setUp(self):
        FakeBrokerSync.seen.clear()
        FakeBrokerSync.answers = dict(DEFAULT)


class Module(WithFake):
    def test_start_asks_for_the_right_link(self):
        self.assertEqual(brokers.start({"provider": "robinhood"}),
                         (200, {"ok": True, "url": "https://robinhood.com/oauth?state=s", "mode": "redirect"}))
        self.assertEqual(brokers.start({"provider": "snaptrade", "broker": "fidelity"})[1]["url"],
                         "https://app.snaptrade.com/p")
        self.assertEqual(FakeBrokerSync.seen, [("POST", "/login/robinhood", {}),
                                               ("POST", "/login/snaptrade", {"broker": "fidelity"})])

    def test_unknown_brokers_are_refused_here(self):
        for payload in ({"provider": "snaptrade", "broker": "robinhood"}, {"provider": "ibkr"}, {}, None, []):
            self.assertEqual(brokers.start(payload), (400, {"ok": False, "error": "unknown_broker"}))
        self.assertEqual(FakeBrokerSync.seen, [])

    def test_only_an_https_link_is_followed(self):
        for url in ("http://robinhood.com/oauth", "javascript:alert(1)", "/stocks", None):
            FakeBrokerSync.answers["/login/robinhood"] = (200, {"url": url, "mode": "redirect"})
            self.assertEqual(brokers.start({"provider": "robinhood"}), (502, {"ok": False, "error": "upstream"}))

    def test_paste_mode_and_error_codes_pass_through(self):
        FakeBrokerSync.answers["/login/robinhood"] = (200, {"url": "https://robinhood.com/oauth", "mode": "paste"})
        self.assertEqual(brokers.start({"provider": "robinhood"})[1]["mode"], "paste")
        FakeBrokerSync.answers["/login/snaptrade"] = (409, {"ok": False, "error": "connected", "message": "x"})
        self.assertEqual(brokers.start({"provider": "snaptrade", "broker": "etrade"}),
                         (409, {"ok": False, "error": "connected"}))  # the English message stays behind

    def test_finish_hands_the_answer_back_and_says_only_ok(self):
        self.assertEqual(brokers.finish(" code=c&state=s "), (200, {"ok": True}))
        self.assertEqual(FakeBrokerSync.seen, [("POST", "/login/robinhood/finish", {"callback": "code=c&state=s"})])
        for bad in ("", "  ", None, "x" * 3001):
            self.assertEqual(brokers.finish(bad), (400, {"ok": False, "error": "bad_callback"}))

    def test_broker_sync_down(self):
        brokers.BROKER_SYNC, saved = f"http://127.0.0.1:{free_port()}", brokers.BROKER_SYNC
        try:
            self.assertEqual(brokers.status(), (502, {"ok": False, "error": "unreachable"}))
        finally:
            brokers.BROKER_SYNC = saved

    def test_wake_only_snaptrade(self):
        self.assertEqual(brokers.wake(["snaptrade", "snaptrade"]), (200, {"ok": True}))
        self.assertEqual(FakeBrokerSync.seen, [("POST", "/wake", {"providers": ["snaptrade"]})])
        for bad in (["robinhood_mcp"], ["ibkr_flex"], [], None, "snaptrade", ["snaptrade", "x"]):
            self.assertEqual(brokers.wake(bad), (400, {"ok": False, "error": "unknown_broker"}))
        self.assertEqual(len(FakeBrokerSync.seen), 1)

    def test_robinhood_return_hands_the_answer_to_the_page(self):
        self.assertEqual(brokers.robinhood_return("code=c&state=s&iss=https%3A%2F%2Fx"),
                         "/stocks?login=robinhood&finish=code%3Dc%26state%3Ds%26iss%3Dhttps%253A%252F%252Fx")
        for bad in ("", "  ", "x" * 3001):
            self.assertEqual(brokers.robinhood_return(bad), "/stocks?login=robinhood&result=bad_callback")

    def test_snaptrade_result(self):
        self.assertEqual([brokers.snaptrade_result(q) for q in
                          ("status=SUCCESS&connection_id=x", "status=ABANDONED", "status=ERROR&error_code=1", "", "status=odd")],
                         ["ok", "abandoned", "error", "error", "error"])
        self.assertEqual(brokers.back("robinhood", "ok"), "/stocks?login=robinhood&result=ok")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Routes(WithFake, Base):
    def setUp(self):
        super().setUp()
        self.gate = app.ADMIN_GATE
        app.ADMIN_GATE = False  # admins are in admin mode at once; non-admins never are
        self.refresh = mock.patch.object(app, "refresh_stocks_soon")
        self.refreshed = self.refresh.start()

    def tearDown(self):
        self.refresh.stop()
        app.ADMIN_GATE = self.gate
        super().tearDown()

    def call(self, path, body=None, groups="homelab-admins", same_origin=True):
        h = {"X-Authentik-Username": "alice", "X-Authentik-Groups": groups}
        if body is not None and same_origin:
            h |= {"X-Requested-With": "dashboard", "Content-Type": "application/json"}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=h,
                                     data=None if body is None else json.dumps(body).encode())
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(req, timeout=5) as r:
                return r.status, r.headers.get("Location"), json.loads(r.read() or b"null")
        except urllib.error.HTTPError as err:
            with err:
                raw = err.read()
            return err.code, err.headers.get("Location"), json.loads(raw) if raw.startswith(b"{") else None

    def test_admin_mode_only(self):
        self.assertEqual(self.call("/api/brokers/status", groups="users")[0], 403)
        self.assertEqual(self.call("/api/brokers/login", {"provider": "robinhood"}, groups="users")[0], 403)
        self.assertEqual(self.call("/api/brokers/robinhood/finish", {"callback": "code=c&state=s"}, groups="users")[0], 403)
        self.assertEqual(self.call("/api/brokers/wake", {"providers": ["snaptrade"]}, groups="users")[0], 403)
        self.assertEqual(FakeBrokerSync.seen, [])  # nothing reached broker-sync
        self.refreshed.assert_not_called()

    def test_a_return_without_the_admin_cookie(self):
        # A broker's cross-site redirect comes without the SameSite=Strict admin cookie: the return
        # still lands on the page, and only the page's own POST (with the cookie) finishes.
        app.ADMIN_GATE = True
        with mock.patch.object(app, "ADMIN_PASSWORD", "pw"), mock.patch.object(app, "ADMIN_SESSION_KEY", b"k" * 32):
            self.assertEqual(self.call("/api/brokers/robinhood/finish", {"callback": "code=c&state=s"})[0], 403)
            code, location, _ = self.call("/api/brokers/robinhood/callback?code=c&state=s")
        self.assertEqual((code, location), (303, "/stocks?login=robinhood&finish=code%3Dc%26state%3Ds"))
        self.assertEqual(FakeBrokerSync.seen, [])

    def test_posts_need_the_same_origin_header(self):
        self.assertEqual(self.call("/api/brokers/login", {"provider": "robinhood"}, same_origin=False)[0], 403)
        self.assertEqual(FakeBrokerSync.seen, [])

    def test_status_and_login(self):
        code, _, out = self.call("/api/brokers/status")
        self.assertEqual((code, out["ibkr_flex"]["expires_on"]), (200, "2027-10-05"))
        code, _, out = self.call("/api/brokers/login", {"provider": "snaptrade", "broker": "fidelity"})
        self.assertEqual((code, out), (200, {"ok": True, "url": "https://app.snaptrade.com/p", "mode": "redirect"}))

    def test_robinhood_returns_to_the_stocks_page_which_finishes(self):
        code, location, _ = self.call("/api/brokers/robinhood/callback?code=c&state=s&iss=x")
        self.assertEqual((code, location), (303, "/stocks?login=robinhood&finish=code%3Dc%26state%3Ds%26iss%3Dx"))
        self.assertEqual(FakeBrokerSync.seen, [])
        code, _, out = self.call("/api/brokers/robinhood/finish", {"callback": "code=c&state=s&iss=x"})
        self.assertEqual((code, out), (200, {"ok": True}))
        self.assertEqual(FakeBrokerSync.seen, [("POST", "/login/robinhood/finish", {"callback": "code=c&state=s&iss=x"})])
        self.refreshed.assert_called_once()
        FakeBrokerSync.answers["/login/robinhood/finish"] = (409, {"ok": False, "error": "expired"})
        code, _, out = self.call("/api/brokers/robinhood/finish", {"callback": "code=c&state=old"})
        self.assertEqual((code, out), (409, {"ok": False, "error": "expired"}))
        self.refreshed.assert_called_once()

    def test_pasted_address_finishes_the_login(self):
        code, _, out = self.call("/api/brokers/robinhood/finish",
                                 {"callback": "http://127.0.0.1:53682/callback?code=c&state=s"})
        self.assertEqual((code, out), (200, {"ok": True}))
        self.refreshed.assert_called_once()

    def test_snaptrade_return_then_the_page_wakes_the_sync(self):
        code, location, _ = self.call("/api/brokers/snaptrade/return?status=SUCCESS&connection_id=x")
        self.assertEqual((code, location), (303, "/stocks?login=snaptrade&result=ok"))
        self.assertEqual(FakeBrokerSync.seen, [])
        code, _, out = self.call("/api/brokers/wake", {"providers": ["snaptrade"]})
        self.assertEqual((code, out), (200, {"ok": True}))
        self.assertEqual(FakeBrokerSync.seen, [("POST", "/wake", {"providers": ["snaptrade"]})])
        self.refreshed.assert_called_once()
        code, location, _ = self.call("/api/brokers/snaptrade/return?status=ABANDONED")
        self.assertEqual(location, "/stocks?login=snaptrade&result=abandoned")


class Refresh(unittest.TestCase):
    def test_the_stocks_cache_is_dropped_and_the_topic_reloaded(self):
        app.sources.CACHE.data["stocks"] = (0, {"ok": True})
        with mock.patch.object(app, "STOCKS_SETTLE", 0.01), mock.patch.object(app.HUB, "poke") as poke:
            app.refresh_stocks_soon()
            for _ in range(100):
                if poke.called:
                    break
                threading.Event().wait(0.01)
        poke.assert_called_once_with("stocks")
        self.assertNotIn("stocks", app.sources.CACHE.data)


if __name__ == "__main__":
    unittest.main()
