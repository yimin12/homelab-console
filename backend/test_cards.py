"""信用卡 page model (cards.py). No network."""
import datetime
import io
import json
import unittest
import unittest.mock
import urllib.error
import urllib.request

import app
import cards
import test_app


class Cards(unittest.TestCase):
    def test_shape(self):
        d = {"month": "2026-11", "totals": {"amount_cents": 30000, "used_cents": 5000, "remaining_cents": 25000},
             "cards": [{"id": "c1", "issuer": "Amex", "name": "Gold", "archived": False, "benefits": [
                 {"id": "b1", "name": "Dining", "cycle": "monthly", "amount_cents": 1000, "used_cents": 0, "remaining_cents": 1000,
                  "period_start": "2026-11-01", "period_end": "2026-11-30", "archived": False, "usages": []},
                 {"id": "b2", "name": "Uber", "cycle": "monthly", "amount_cents": 1500, "used_cents": 1500, "remaining_cents": 0,
                  "period_start": "2026-11-01", "period_end": "2026-11-30", "archived": False, "usages": [{"id": "u", "used_on": "2026-11-02", "amount_cents": 1500}]},
                 {"id": "b3", "name": "Old", "archived": True}]},
                 {"id": "c2", "name": "Closed", "archived": True, "benefits": []}]}
        out = cards.shape_month(d, datetime.date(2026, 11, 25))
        self.assertEqual([c["name"] for c in out["cards"]], ["Gold"])
        self.assertEqual([b["id"] for b in out["cards"][0]["benefits"]], ["b1", "b2"])
        self.assertEqual(out["cards"][0]["remaining"], 1000)
        self.assertEqual([e["id"] for e in out["expiring"]], ["b1"])  # 5 days left, money left; b2 is used up
        self.assertEqual(out["expiring"][0]["days_left"], 5)
        self.assertEqual(cards.shape_month(d, datetime.date(2026, 11, 10))["expiring"], [])  # 20 days left

    def test_usage_validation(self):
        self.assertEqual(cards.record_usage({"benefit_id": "../x", "amount": 1, "used_on": "2026-11-01"})[0], 400)
        self.assertEqual(cards.record_usage({"benefit_id": "b1", "amount": "x", "used_on": "2026-11-01"})[0], 400)
        self.assertEqual(cards.record_usage({"benefit_id": "b1", "amount": 5, "used_on": "nope"})[0], 400)
        self.assertEqual(cards.record_usage({"benefit_id": "b1", "amount": 0, "used_on": "2026-11-01"})[0], 400)
        self.assertEqual(cards.record_usage({"benefit_id": "b1", "amount": -5, "used_on": "2026-11-01"})[0], 400)
        cards.QUANT_API = "http://127.0.0.1:9"  # nothing listens: a clean 502, not an exception
        self.assertEqual(cards.record_usage({"benefit_id": "b1", "amount": 5, "used_on": "2026-11-01"})[0], 502)
        self.assertIsNone(cards.MONTH_RE.fullmatch("2026-11\n"))

    def test_new_fields_pass_through(self):
        posting = {"id": "p1", "kind": "credit", "description": "AMEX DINING CREDIT", "amount_cents": 1000,
                   "transaction_date": "2026-11-05", "posted_date": "2026-11-06", "match_status": "auto", "match_reason": "rule"}
        d = {"month": "2026-11", "totals": {},
             "cards": [{"id": "c1", "issuer": "Amex", "name": "Gold", "archived": False, "annual_fee_cents": 32500,
                        "last_fee_posted_on": "2026-03-02", "benefits": [
                 {"id": "b1", "name": "Dining", "cycle": "monthly", "amount_cents": 1000, "used_cents": 1500, "remaining_cents": 0,
                  "used_manual_cents": 500, "used_auto_cents": 1000, "over_amount": True, "period_end": "2026-11-30",
                  "usages": [], "postings": [posting]}]},
                       {"id": "c2", "name": "New", "annual_fee_cents": None, "last_fee_posted_on": None, "benefits": [
                 {"id": "b2", "name": "Old shape", "amount_cents": 100}]}]}
        out = cards.shape_month(d, datetime.date(2026, 11, 10))
        gold, new = out["cards"]
        self.assertEqual((gold["annual_fee"], gold["last_fee_posted_on"]), (32500, "2026-03-02"))
        self.assertEqual((new["annual_fee"], new["last_fee_posted_on"]), (None, None))  # null stays null ("—")
        b = gold["benefits"][0]
        self.assertEqual((b["used"], b["used_manual"], b["used_auto"], b["over_amount"]), (1500, 500, 1000, True))
        self.assertEqual(b["postings"], [{"id": "p1", "kind": "credit", "description": "AMEX DINING CREDIT", "amount": 1000,
                                          "transaction_date": "2026-11-05", "posted_date": "2026-11-06", "match_status": "auto"}])
        old = new["benefits"][0]  # an older Financial Brain without the split
        self.assertEqual((old["used_manual"], old["used_auto"], old["over_amount"], old["postings"]), (None, None, False, []))


class Pending(unittest.TestCase):
    """The 待确认 count: one GET of /postings?status=unmatched, never a write."""

    def setUp(self):
        self.saved = cards.QUANT_API

    def tearDown(self):
        cards.QUANT_API = self.saved

    def fake(self, body, seen):
        class Resp:
            status = 200
            def read(self):
                return json.dumps(body).encode()
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=None):
            seen.append((req.get_method(), req.full_url, req.data))
            return Resp()
        return urlopen

    def test_count_is_one_get(self):
        seen = []
        with unittest.mock.patch("urllib.request.urlopen", self.fake({"postings": [{"id": "a"}, {"id": "b"}]}, seen)):
            self.assertEqual(cards.load_pending(), 2)
        self.assertEqual(seen, [("GET", cards.QUANT_API + "/api/v1/card-benefits/postings?status=unmatched", None)])

    def test_bad_answers_hide_the_count(self):
        for body in ({"error": "x"}, [], {"postings": None}):
            with unittest.mock.patch("urllib.request.urlopen", self.fake(body, [])):
                self.assertIsNone(cards.load_pending(), body)
        cards.QUANT_API = "http://127.0.0.1:9"  # nothing listens
        self.assertIsNone(cards.load_pending())

    def test_topic_carries_pending(self):
        month = {"month": "2026-11", "totals": {}, "cards": []}
        seen = []

        def urlopen(req, timeout=None):
            seen.append(req.get_method())
            body = {"postings": [{"id": "a"}]} if "postings" in req.full_url else month
            return self.fake(body, [])(req, timeout)
        with unittest.mock.patch("urllib.request.urlopen", urlopen):
            out = cards.load_cards()
        self.assertEqual(out["pending"], 1)
        self.assertEqual(seen, ["GET", "GET"])


def fake_quant(routes, seen):
    """urlopen standing in for Financial Brain: routes maps (method, path after /card-benefits) to
    (status, body); a status >= 400 raises HTTPError with the body as problem+json."""
    class Resp:
        def __init__(self, status, body):
            self.status, self.body = status, body
        def read(self):
            return json.dumps(self.body).encode()
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        sub = req.full_url[len(cards.QUANT_API + cards.BASE):]
        seen.append((req.get_method(), sub, json.loads(req.data) if req.data else None))
        status, body = routes.get((req.get_method(), sub), (404, {"title": "Not Found"}))
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "x", {}, io.BytesIO(json.dumps(body).encode()))
        return Resp(status, body)
    return urlopen


A1 = "11111111-1111-4111-8111-111111111111"


def alert(n, severity, day, kind="subscription", **kw):
    return {"id": f"{n:08d}-0000-4000-8000-000000000000", "kind": kind, "rule": "price_increase", "severity": severity,
            "status": "open", "merchant": f"M{n}", "occurred_on": day, "amount_cents": 100 * n,
            "monthly_savings_cents": 50, "one_time_cents": 0, "explanation": "x", "details": {}, "card_id": None,
            "card_name": "Gold", "card_linked": True, "account_name": "Amex", "account_mask": "1001",
            "transactions": [], "first_detected_at": "2026-11-01T00:00:00Z", "status_changed_at": None, **kw}


SUMMARY = {"transactions": 120, "first_transaction_on": "2025-01-02", "last_synced_at": "2026-11-17T10:00:00Z",
           "unlinked_accounts": 0, "monthly_savings_cents": 4350, "one_time_cents": 1999,
           "kinds": [{"kind": "subscription", "open": 3, "monthly_savings_cents": 2000, "one_time_cents": 0},
                     {"kind": "fee", "open": 1, "monthly_savings_cents": 350, "one_time_cents": 0},
                     {"kind": "anomaly", "open": 2, "monthly_savings_cents": 0, "one_time_cents": 1999}],
           "wrong_card": {"monthly_missed_cents": 2000, "days": 90, "purchases": 14}}


class SpendAlerts(unittest.TestCase):
    """消费提醒: summary + top open alerts, 404 = not enabled, status writes."""

    def setUp(self):
        self.saved = cards.QUANT_API

    def tearDown(self):
        cards.QUANT_API = self.saved

    def run_with(self, routes, fn, *args):
        seen = []
        with unittest.mock.patch("urllib.request.urlopen", fake_quant(routes, seen)):
            return fn(*args), seen

    def test_summary_and_top_five(self):
        alerts = [alert(1, "low", "2026-11-15"), alert(2, "high", "2026-11-01"), alert(3, "medium", "2026-11-10"),
                  alert(4, "high", "2026-11-12", kind="anomaly"), alert(5, "low", "2026-11-16"), alert(6, "medium", "2026-11-02"),
                  alert(7, "high", "2026-10-30", status="dismissed")]  # not open: never shown
        routes = {("GET", "/spend-alerts/summary"): (200, SUMMARY), ("GET", "/spend-alerts?status=open"): (200, {"alerts": alerts})}
        (code, out), seen = self.run_with(routes, cards.load_spend_alerts)
        self.assertEqual(code, 200)
        self.assertEqual([m for m, _, _ in seen], ["GET", "GET"])  # reading never writes
        self.assertEqual((out["ok"], out["enabled"], out["monthly_savings"], out["one_time"]), (True, True, 4350, 1999))
        self.assertEqual(out["open"], {"subscription": 3, "fee": 1, "anomaly": 2, "wrong_card": 0})  # missing kind = 0
        self.assertEqual(out["open_total"], 6)
        # high → low, newest first within a severity; at most five
        self.assertEqual([a["merchant"] for a in out["alerts"]], ["M4", "M2", "M3", "M6", "M5"])
        a = out["alerts"][0]
        self.assertEqual((a["kind"], a["severity"], a["amount"], a["card_name"], a["account_mask"]), ("anomaly", "high", 400, "Gold", "1001"))

    def test_empty(self):
        routes = {("GET", "/spend-alerts/summary"): (200, {"monthly_savings_cents": 0, "kinds": []}),
                  ("GET", "/spend-alerts?status=open"): (200, {"alerts": []})}
        (code, out), _ = self.run_with(routes, cards.load_spend_alerts)
        self.assertEqual((code, out["enabled"], out["alerts"], out["open_total"]), (200, True, [], 0))

    def test_not_deployed_is_not_enabled(self):
        (code, out), _ = self.run_with({}, cards.load_spend_alerts)  # every path 404
        self.assertEqual((code, out), (200, {"ok": True, "enabled": False}))
        # summary there but the list 404s (half-deployed): still "not enabled", not a 500
        (code, out), _ = self.run_with({("GET", "/spend-alerts/summary"): (200, SUMMARY)}, cards.load_spend_alerts)
        self.assertEqual((code, out["enabled"]), (200, False))

    def test_spend_advice(self):
        advice = {"report": {"summary": "s", "cuts": []}, "months": [{"month": "2026-11", "spend_cents": 1}]}
        (code, out), seen = self.run_with({("GET", "/spend-advice"): (200, advice)}, cards.load_spend_advice)
        self.assertEqual((code, out["ok"], out["enabled"], out["report"], out["months"]), (200, True, True, advice["report"], advice["months"]))
        self.assertEqual([m for m, _, _ in seen], ["GET"])
        (code, out), _ = self.run_with({}, cards.load_spend_advice)  # not deployed in Financial Brain yet
        self.assertEqual((code, out), (200, {"ok": True, "enabled": False}))
        (code, out), _ = self.run_with({("GET", "/spend-advice"): (500, {"title": "boom"})}, cards.load_spend_advice)
        self.assertEqual((code, out["ok"]), (502, False))

    def test_upstream_errors(self):
        (code, out), _ = self.run_with({("GET", "/spend-alerts/summary"): (500, {"title": "boom"})}, cards.load_spend_alerts)
        self.assertEqual(code, 502)
        self.assertFalse(out["ok"])
        self.assertIn("500", out["error"])
        cards.QUANT_API = "http://127.0.0.1:9"  # nothing listens: a clean 502, not an exception
        self.assertEqual(cards.load_spend_alerts(), (502, {"ok": False, "error": "Financial Brain 连不上"}))
        self.assertEqual(cards.set_spend_alert_status(A1, {"status": "dismissed"})[0], 502)

    def test_set_status(self):
        done = alert(1, "high", "2026-11-01", status="dismissed")
        (code, out), seen = self.run_with({("POST", f"/spend-alerts/{A1}/status"): (200, done)},
                                          cards.set_spend_alert_status, A1, {"status": "dismissed", "extra": 1})
        self.assertEqual((code, out["ok"], out["alert"]["status"]), (200, True, "dismissed"))
        self.assertEqual(seen, [("POST", f"/spend-alerts/{A1}/status", {"status": "dismissed"})])  # only status passes
        (code, out), _ = self.run_with({}, cards.set_spend_alert_status, A1, {"status": "not_suspicious"})
        self.assertEqual((code, out["ok"]), (404, False))
        self.assertIn("找不到", out["error"])
        (code, out), _ = self.run_with({("POST", f"/spend-alerts/{A1}/status"): (409, {"title": "Conflict"})},
                                       cards.set_spend_alert_status, A1, {"status": "open"})
        self.assertEqual((code, out["error"]), (409, "Conflict"))

    def test_status_validation(self):
        for aid, body in (("../x", {"status": "dismissed"}), (A1 + "/../y", {"status": "dismissed"}),
                          (A1, {"status": "deleted"}), (A1, {}), (A1, [1])):
            (code, _), seen = self.run_with({}, cards.set_spend_alert_status, aid, body)
            self.assertEqual(code, 400, (aid, body))
            self.assertEqual(seen, [])  # nothing reaches Financial Brain


class SpendAlertsHTTP(test_app.Base):
    """/api/cards/spend-alerts: admin mode for reading and for writing."""

    def setUp(self):
        self.saved = (app.ADMIN_PASSWORD, app.ADMIN_GATE, app.ADMIN_SESSION_KEY, cards.QUANT_API)
        app.ADMIN_PASSWORD, app.ADMIN_GATE, app.ADMIN_SESSION_KEY = "pw-for-tests", True, b"k" * 32
        app._ADMIN_FAILS.clear()
        cards.QUANT_API = "http://127.0.0.1:9"  # nothing listens

    def tearDown(self):
        app.ADMIN_PASSWORD, app.ADMIN_GATE, app.ADMIN_SESSION_KEY, cards.QUANT_API = self.saved

    req = test_app.AdminMode.req
    unlock = test_app.AdminMode.unlock

    def test_admin_mode_required(self):
        status = f"/api/cards/spend-alerts/{A1}/status"
        body = json.dumps({"status": "dismissed"}).encode()
        for groups in ("homelab-admins", "users"):  # locked admin, and not an admin at all
            self.assertEqual(self.req("GET", "/api/cards/spend-alerts", groups=groups)[0], 403)
            code, _, out = self.req("POST", status, body, groups=groups)
            self.assertEqual(code, 403)
            self.assertTrue(out["admin"])
        cookie = self.unlock("pw-for-tests")[1]["Set-Cookie"].split(";")[0]
        self.assertEqual(self.req("POST", status, body, groups="users", cookie=cookie)[0], 403)  # left the group
        # Unlocked: passes through (Financial Brain is down here, so a clean 502 with a message)
        code, _, out = self.req("GET", "/api/cards/spend-alerts", cookie=cookie)
        self.assertEqual((code, out["error"]), (502, "Financial Brain 连不上"))
        self.assertEqual(self.req("POST", status, body, cookie=cookie)[0], 502)
        self.assertEqual(self.req("POST", "/api/cards/spend-alerts/x/status", body, cookie=cookie)[0], 400)
        self.assertEqual(self.req("POST", status, b"not json", cookie=cookie)[0], 400)


if __name__ == "__main__":
    unittest.main()
