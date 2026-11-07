"""Tests for integrations.py: parsers against fake HTTP servers, isolation and the output shape. No network."""
import http.server
import json
import os
import socket
import threading
import unittest

import integrations as ig
import sources


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Fake(http.server.BaseHTTPRequestHandler):
    routes = {}
    seen = []

    def log_message(self, *a):
        pass

    def _answer(self):
        Fake.seen.append((self.path, dict(self.headers)))
        path = self.path.split("?")[0]
        body, ctype, extra = Fake.routes.get(path, (None, None, {}))
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/json")
        for k, v in extra.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _answer


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", cls.port), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        Fake.routes, Fake.seen = {}, []
        sources.CACHE.data.clear()


class Parsers(Base):
    def test_adguard(self):
        ig.URL["adguard-a"] = self.base
        os.environ.update(ADGUARD_USERNAME="u", ADGUARD_PASSWORD="p")
        Fake.routes["/control/stats"] = ({"num_dns_queries": 1000, "num_blocked_filtering": 125, "avg_processing_time": 0.0042,
                                          "top_blocked_domains": [{"ads.example": 40}], "dns_queries": list(range(30))}, None, {})
        d = ig.adguard("adguard-a")()
        self.assertEqual([m["value"] for m in d["metrics"]], [1000, 12.5, 4.2])
        self.assertEqual(d["items"][0]["title"], "ads.example")
        self.assertEqual(len(d["spark"]), 24)
        self.assertTrue(Fake.seen[0][1]["Authorization"].startswith("Basic "))

    def test_kuma_metrics(self):
        ig.URL["kuma"] = self.base
        os.environ.update(KUMA_USERNAME="u", KUMA_PASSWORD="p")
        text = ('# HELP monitor_status x\nmonitor_status{monitor_name="dns",monitor_type="dns"} 1\n'
                'monitor_status{monitor_name="nas",monitor_type="http"} 0\nmonitor_response_time{monitor_name="dns"} 3\n')
        Fake.routes["/metrics"] = (text.encode(), "text/plain", {})
        d = ig.kuma()
        self.assertEqual(d["metrics"][0]["value"], "1/2")
        self.assertEqual(d["items"], [{"title": "nas", "right": "离线"}])

    def test_jellyfin(self):
        ig.URL["jellyfin"] = self.base
        os.environ["JELLYFIN_API_KEY"] = "k"
        Fake.routes["/Sessions"] = ([{"UserName": "me", "DeviceName": "tv", "PlayState": {"PositionTicks": 50},
                                      "NowPlayingItem": {"Name": "Ep 1", "SeriesName": "Show", "RunTimeTicks": 200}}, {"UserName": "x"}], None, {})
        Fake.routes["/Items/Counts"] = ({"MovieCount": 3, "SeriesCount": 2}, None, {})
        d = ig.jellyfin()
        self.assertEqual(d["metrics"][0]["value"], 1)
        self.assertEqual(d["items"][0], {"title": "Show · Ep 1", "sub": "me · tv", "right": "25%"})

    def test_readeck_total_from_header(self):
        ig.URL["readeck"] = self.base
        os.environ["READECK_TOKEN"] = "t"
        Fake.routes["/api/bookmarks"] = ([{"title": "A", "site_name": "s", "reading_time": 4}], None, {"Total-Count": "17"})
        d = ig.readeck()
        self.assertEqual(d["metrics"][0]["value"], 17)
        self.assertEqual(d["items"][0]["right"], "4 分钟")


class Isolation(Base):
    def test_missing_credential_and_failure_are_contained(self):
        os.environ.pop("PBS_TOKEN_ID", None)
        saved = dict(ig.INTEGRATIONS)
        try:
            ig.INTEGRATIONS.clear()
            ig.INTEGRATIONS.update({"pbs": (60, ig.pbs), "boom": (60, lambda: 1 / 0), "fine": (60, lambda: {"metrics": [{"label": "x", "value": 1}]})})
            apps = ig.load_appinfo()["apps"]
        finally:
            ig.INTEGRATIONS.clear()
            ig.INTEGRATIONS.update(saved)
        self.assertIn("PBS_TOKEN_ID", apps["pbs"]["error"])
        self.assertEqual(apps["boom"], {"error": "暂时取不到数据"})
        self.assertEqual(apps["fine"]["metrics"][0]["value"], 1)

    def test_no_secret_in_output(self):
        ig.URL["paperless"] = self.base
        os.environ["PAPERLESS_TOKEN"] = "SECRET-TOKEN-123"
        Fake.routes["/api/statistics/"] = ({"documents_total": 9, "documents_inbox": 2, "tag_count": 4}, None, {})
        Fake.routes["/api/documents/"] = ({"results": [{"title": "Bill", "added": "2026-11-06T10:00:00Z"}]}, None, {})
        out = json.dumps(ig.paperless(), ensure_ascii=False)
        self.assertNotIn("SECRET-TOKEN-123", out)
        self.assertIn("收件箱", out)

    def test_every_integration_targets_a_catalogue_app_or_dev_entry(self):
        cat = json.load(open(os.path.join(os.path.dirname(__file__), "apps.json"), encoding="utf8"))
        ids = {a["id"] for a in cat["apps"]} | {"ai-usage", "ci-cd"}
        self.assertEqual(set(ig.INTEGRATIONS) - ids, set())


if __name__ == "__main__":
    unittest.main()
