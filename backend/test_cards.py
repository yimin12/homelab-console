"""信用卡 page model (cards.py). No network."""
import datetime
import json
import unittest
import unittest.mock

import cards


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


if __name__ == "__main__":
    unittest.main()
