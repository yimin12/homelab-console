"""股票 page model (stocks.py). No network."""
import json
import unittest
import unittest.mock

import sources
import stocks

PORTFOLIO = {
    "totals": {"value_cents": 12000000, "cash_cents": -1250000, "cost_basis_cents": 12100000, "unrealized_cents": None,
               "day_change_cents": -7500, "positions_missing_cost": 2, "positions_missing_day_change": 4},
    "accounts": [
        {"import_id": "a", "broker": "ibkr", "account_label": "••0042", "source": "api", "as_of": "2024-06-13",
         "value_cents": 1800000, "cash_cents": 275000, "position_count": 3, "warnings": []},
        {"import_id": "b", "broker": "robinhood", "account_label": "Demo Individual", "source": "api", "as_of": "2024-06-16",
         "value_cents": 8200000, "cash_cents": -1650000, "position_count": 7, "warnings": ["x"]}],
    "holdings": [
        {"symbol": "DEMO  240621C00050000", "description": None, "asset_class": "option", "quantity": -2, "last_price": 0.75,
         "market_value_cents": -15000, "cost_basis_cents": None, "unrealized_cents": None, "day_change_cents": None,
         "weight": -0.00125, "positions": [{"broker": "robinhood"}]},
        {"symbol": "DMOE", "description": "Demo Equity", "asset_class": "security", "quantity": 12, "last_price": 80.5,
         "market_value_cents": 96600, "cost_basis_cents": 84000, "unrealized_cents": 12600, "day_change_cents": 0,
         "weight": 0.00805, "positions": [{"broker": "ibkr"}, {"broker": "fidelity"}]},
        {"symbol": "USD", "asset_class": "cash", "market_value_cents": 4200}],
    "sync": [{"provider": "snaptrade", "status": "ok", "message": None, "credential_expires_on": None,
              "checked_at": "2024-06-16T11:12:00.000Z"}],
}


class Shape(unittest.TestCase):
    def test_shape(self):
        out = stocks.shape_portfolio(PORTFOLIO)
        t = out["totals"]
        self.assertEqual((t["value"], t["cash"], t["day_change"]), (12000000, -1250000, -7500))
        self.assertIsNone(t["unrealized"])  # null stays null: the page shows "—", never 0
        self.assertEqual([a["broker"] for a in out["accounts"]], ["robinhood", "ibkr"])  # largest first
        self.assertEqual(out["accounts"][0]["warnings"], ["x"])
        self.assertIsNone(t["cash_split"])  # this fixture's cash total is not its accounts' sum: no split shown
        self.assertEqual(t["accounts_sum"], 1800000 + 8200000)
        self.assertEqual([h["symbol"] for h in out["holdings"]], ["DMOE", "DEMO  240621C00050000"])  # cash left out
        nvda, opt = out["holdings"]
        self.assertEqual(nvda["day_change"], 0)  # a real 0 stays 0
        self.assertEqual(nvda["brokers"], ["fidelity", "ibkr"])
        self.assertIsNone(opt["cost_basis"])
        self.assertIsNone(opt["day_change"])
        self.assertEqual(opt["option"], {"underlying": "DEMO", "expiry": "2024-06-21", "type": "call", "strike": 50.0})
        self.assertEqual(out["sync"][0]["checked_at"], "2024-06-16T11:12:00.000Z")

    def test_option_symbols(self):
        self.assertEqual(stocks.option_of("DMOP240719P00008000")["strike"], 8.0)
        self.assertEqual(stocks.option_of("DMOP240719P00008000")["type"], "put")
        self.assertIsNone(stocks.option_of("DMOE"))
        self.assertIsNone(stocks.option_of(None))

    def test_bad_shape(self):
        with self.assertRaises(ValueError):
            stocks.shape_portfolio({"error": "x"})
        with self.assertRaises(ValueError):
            stocks.shape_portfolio([])


class Accounts(unittest.TestCase):
    def test_account_detail(self):
        d = json.loads(json.dumps(PORTFOLIO))
        d["accounts"][1].update({"account_key": "robinhood:account:0057", "reported_value_cents": 8250000, "holdings": [
            {"symbol": "DMOA", "description": "Demo Account Equity", "asset_class": "security", "quantity": 2, "last_price": 75.0,
             "market_value_cents": 15000, "cost_basis_cents": 11000, "day_change_cents": None},
            {"symbol": "USD", "description": None, "asset_class": "cash", "quantity": None, "last_price": None,
             "market_value_cents": -1650000, "cost_basis_cents": None, "day_change_cents": None}]})
        rh = stocks.shape_portfolio(d)["accounts"][0]
        self.assertEqual((rh["key"], rh["reported"]), ("robinhood:account:0057", 8250000))
        aapl, cash = rh["holdings"]
        self.assertEqual(aapl["unrealized"], 4000)
        self.assertIsNone(aapl["day_change"])  # not reported stays null
        self.assertIsNone(cash["unrealized"])

    def test_cash_and_margin_apart_only_when_exact(self):
        d = json.loads(json.dumps(PORTFOLIO))
        d["totals"]["cash_cents"] = 275000 - 1650000
        self.assertEqual(stocks.shape_portfolio(d)["totals"]["cash_split"], {"held": 275000, "borrowed": -1650000})
        d["totals"]["cash_cents"] += 1
        self.assertIsNone(stocks.shape_portfolio(d)["totals"]["cash_split"])

    def test_older_api_without_detail(self):
        a = stocks.shape_portfolio(PORTFOLIO)["accounts"][1]
        self.assertEqual((a["key"], a["reported"], a["holdings"]), ("ibkr:••0042", None, []))


LIVE = {
    "status": "live", "message": None, "checked_at": "2024-06-17T15:05:00.000Z", "last_session": "2024-06-17",
    "totals": {"value_cents": 12001800, "cash_cents": -1250000, "unrealized_cents": 23000, "day_change_cents": 6800,
               "holdings_missing_day_change": 1, "holdings_not_quoted": 1},
    "holdings": [
        {"symbol": "DMOE", "asset_class": "security", "price": 82.0, "price_time": "2024-06-17T15:04:00Z", "quoted": True,
         "market_value_cents": 98400, "day_change_cents": 1800, "unrealized_cents": 14400, "weight": 0.0082,
         "underlying_price": None},
        {"symbol": "DEMO  240621C00050000", "asset_class": "option", "price": 0.75, "price_time": None, "quoted": False,
         "market_value_cents": -15000, "day_change_cents": None, "unrealized_cents": None, "weight": -0.00125,
         "underlying_price": 49.5}],
}
NET = {"session": "2024-06-17", "previous_close_cents": 11990000, "points": [
    {"at": "2024-06-17T14:31:00.000Z", "value_cents": 1}, {"at": "2024-06-17T14:34:00.000Z", "value_cents": 2},
    {"at": "2024-06-17T14:35:00.000Z", "value_cents": 3}, {"at": "bad", "value_cents": 4},
    {"at": "2024-06-17T14:36:00.000Z", "value_cents": None}]}
SPARK = {"session": "2024-06-17", "series": [
    {"symbol": "DMOE", "points": [{"at": "2024-06-17T14:35:00Z", "price": 81.234567}, {"at": "2024-06-17T14:30:00Z", "price": 80.0}]},
    {"symbol": "ONE", "points": [{"at": "2024-06-17T14:30:00Z", "price": 1.0}]},
    {"symbol": None, "points": []}]}


class Late(unittest.TestCase):
    NOW = 1_765_300_000  # 2025-12-09T17:06:40Z

    def at(self, minutes_ago):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(self.NOW - minutes_ago * 60, timezone.utc).isoformat().replace("+00:00", "Z")

    def test_late_after_three_intervals(self):
        sync = [{"provider": "snaptrade", "checked_at": self.at(14)},  # 5-minute provider, under 15 minutes
                {"provider": "robinhood_mcp", "checked_at": self.at(16)},
                {"provider": "ibkr_flex", "checked_at": self.at(170)},  # hourly, under 3 hours
                {"provider": "ibkr_flex", "checked_at": self.at(200)}]
        stocks.mark_late(sync, self.NOW)
        self.assertEqual([s["late_minutes"] for s in sync], [None, 16, None, 200])

    def test_never_late_without_an_interval_or_a_time(self):
        sync = [{"provider": "someday", "checked_at": self.at(10_000)}, {"provider": "snaptrade", "checked_at": None},
                {"provider": "snaptrade", "checked_at": "not a time"}, {"provider": "snaptrade"}]
        stocks.mark_late(sync, self.NOW)
        self.assertEqual([s["late_minutes"] for s in sync], [None] * 4)


class Live(unittest.TestCase):
    def test_quotes_over_the_statement(self):
        out = stocks.shape_portfolio(PORTFOLIO)
        accounts = json.loads(json.dumps(out["accounts"]))
        q = stocks.apply_live(out, LIVE)
        self.assertEqual((q["status"], q["session"], q["not_quoted"]), ("live", "2024-06-17", 1))
        t = out["totals"]
        self.assertEqual((t["value"], t["statement_value"], t["day_change"], t["unrealized"]), (12001800, 12000000, 6800, 23000))
        self.assertEqual(t["missing_day_change"], 1)
        self.assertEqual(t["cash"], -1250000)
        self.assertEqual(out["accounts"], accounts)  # accounts stay as stated
        nvda, opt = out["holdings"]
        self.assertEqual((nvda["price"], nvda["value"], nvda["day_change"], nvda["unrealized"]), (82.0, 98400, 1800, 14400))
        self.assertTrue(nvda["quoted"])
        self.assertEqual(nvda["cost_basis"], 84000)  # cost basis and brokers still from the statement
        self.assertEqual(nvda["brokers"], ["fidelity", "ibkr"])
        self.assertFalse(opt["quoted"])
        self.assertEqual(opt["underlying_price"], 49.5)

    def test_no_quotes_keeps_the_statement(self):
        for status in ("unconfigured", "unavailable"):
            out = stocks.shape_portfolio(PORTFOLIO)
            before = json.loads(json.dumps(out))
            q = stocks.apply_live(out, {**LIVE, "status": status, "message": "Quotes could not be read."})
            self.assertEqual((q["status"], q["message"]), (status, "Quotes could not be read."))
            self.assertEqual(out, before)

    def test_holding_missing_from_quotes_keeps_its_statement(self):
        out = stocks.shape_portfolio(PORTFOLIO)
        stocks.apply_live(out, {**LIVE, "holdings": LIVE["holdings"][:1]})
        opt = [h for h in out["holdings"] if h["class"] == "option"][0]
        self.assertEqual((opt["value"], opt["quoted"], opt["underlying_price"]), (-15000, False, None))

    def test_bad_live_shape(self):
        out = stocks.shape_portfolio(PORTFOLIO)
        for bad in ([], {"status": "live"}, {"totals": {}, "holdings": None}):
            with self.assertRaises(ValueError):
                stocks.apply_live(out, bad)

    def test_net_value_one_point_per_five_minutes(self):
        nv = stocks.shape_net_value(NET)
        self.assertEqual((nv["session"], nv["previous_close"]), ("2024-06-17", 11990000))
        # 14:31 and 14:34 share a slot (the newer wins); 14:35 opens the next; bad points are left out.
        self.assertEqual([c for _, c in nv["points"]], [2, 3])
        from datetime import datetime, timezone
        at = lambda h, m: int(datetime(2024, 6, 17, h, m, tzinfo=timezone.utc).timestamp())
        self.assertEqual([t for t, _ in nv["points"]], [at(14, 34), at(14, 35)])
        with self.assertRaises(ValueError):
            stocks.shape_net_value({"points": None})

    def test_sparklines(self):
        sp = stocks.shape_sparklines(SPARK)
        self.assertEqual(sp["series"], {"DMOE": [80.0, 81.2346]})  # oldest first; one point is no line
        with self.assertRaises(ValueError):
            stocks.shape_sparklines({})


def responder(bodies, seen):
    """A urlopen stand-in: path -> body (dict) or an exception to raise."""
    import urllib.error

    class Resp:
        def __init__(self, body):
            self.body = body
        def read(self):
            return json.dumps(self.body).encode()
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def fake(req, timeout=None):
        seen.append((req.get_method(), req.full_url, req.data))
        body = bodies.get(req.full_url[len(stocks.QUANT_API):])
        if isinstance(body, Exception):
            raise body
        if body is None:
            raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)
        return Resp(body)
    return fake


ALL = {stocks.PATH: PORTFOLIO, stocks.LIVE_PATH: LIVE, stocks.NET_PATH: NET, stocks.SPARK_PATH: SPARK}


class Upstream(unittest.TestCase):
    def setUp(self):
        self.saved = stocks.QUANT_API
        sources.CACHE.data.pop("t-stocks", None)

    def tearDown(self):
        stocks.QUANT_API = self.saved
        sources.CACHE.data.pop("t-stocks", None)

    def test_only_get(self):
        seen = []
        with unittest.mock.patch("urllib.request.urlopen", responder(ALL, seen)):
            out = stocks.load_stocks()
        self.assertEqual(out["totals"]["value"], 12001800)
        self.assertEqual(out["quotes"]["status"], "live")
        self.assertEqual(len(out["intraday"]["points"]), 2)
        self.assertEqual(list(out["sparklines"]["series"]), ["DMOE"])
        self.assertEqual((out["failed"], out["every"]), ([], 300))
        self.assertGreater(out["sync"][0]["late_minutes"], 0)  # the fixture's snaptrade report is long past
        self.assertEqual(seen, [("GET", stocks.QUANT_API + p, None)
                                for p in (stocks.PATH, stocks.LIVE_PATH, stocks.NET_PATH, stocks.SPARK_PATH)])
        # Nothing in the module may write: no other method or path to Financial Brain.
        src = open(stocks.__file__).read()
        for word in ("POST", "PUT", "PATCH", "DELETE", "/sync", "/imports", "/snapshots", "order"):
            self.assertNotIn(word, src, word)

    def test_parts_fail_alone(self):
        import urllib.error
        bodies = {**ALL, stocks.LIVE_PATH: urllib.error.URLError("down"), stocks.SPARK_PATH: {"nope": 1}}
        with unittest.mock.patch("urllib.request.urlopen", responder(bodies, [])):
            out = stocks.load_stocks()
        self.assertEqual(out["totals"]["value"], 12000000)  # the statement, since there are no quotes
        self.assertEqual(out["quotes"], {"status": "unreachable"})
        self.assertIsNone(out["sparklines"])
        self.assertEqual(len(out["intraday"]["points"]), 2)
        self.assertEqual(out["failed"], ["live", "sparklines"])

    def test_bad_live_body_is_unreachable(self):
        with unittest.mock.patch("urllib.request.urlopen", responder({**ALL, stocks.LIVE_PATH: {"x": 1}}, [])):
            out = stocks.load_stocks()
        self.assertEqual((out["quotes"], out["failed"]), ({"status": "unreachable"}, ["live"]))

    def test_fetched_once_per_interval(self):
        seen = []
        with unittest.mock.patch("urllib.request.urlopen", responder(ALL, seen)):
            for _ in range(3):
                sources.CACHE.get("t-stocks", stocks.EVERY, stocks.load_stocks)
        self.assertEqual(len(seen), 4)  # one round of four GETs, then the cache

    def test_down_is_a_clean_error(self):
        stocks.QUANT_API = "http://127.0.0.1:9"  # nothing listens
        got = sources.CACHE.get("t-stocks", 60, stocks.load_stocks)
        self.assertFalse(got["ok"])

    def test_upstream_http_error_and_bad_json(self):
        import urllib.error
        def boom(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 500, "x", {}, None)
        with unittest.mock.patch("urllib.request.urlopen", boom):
            self.assertFalse(sources.CACHE.get("t-stocks", 60, stocks.load_stocks)["ok"])


if __name__ == "__main__":
    unittest.main()
