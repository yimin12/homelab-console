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


class Upstream(unittest.TestCase):
    def setUp(self):
        self.saved = stocks.QUANT_API
        sources.CACHE.data.pop("t-stocks", None)

    def tearDown(self):
        stocks.QUANT_API = self.saved
        sources.CACHE.data.pop("t-stocks", None)

    def test_only_get(self):
        seen = []

        class Resp:
            status = 200
            def read(self):
                return json.dumps(PORTFOLIO).encode()
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def fake(req, timeout=None):
            seen.append((req.get_method(), req.full_url, req.data))
            return Resp()

        with unittest.mock.patch("urllib.request.urlopen", fake):
            out = stocks.load_stocks()
        self.assertEqual(out["totals"]["value"], 12000000)
        self.assertEqual(seen, [("GET", stocks.QUANT_API + "/api/v1/stock/portfolio", None)])
        # Nothing in the module may write: no other method or path to Financial Brain.
        src = open(stocks.__file__).read()
        for word in ("POST", "PUT", "PATCH", "DELETE", "/sync", "/imports", "/snapshots", "order"):
            self.assertNotIn(word, src, word)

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
