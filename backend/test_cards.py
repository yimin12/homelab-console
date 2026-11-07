"""信用卡 page model (cards.py). No network."""
import datetime
import unittest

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


if __name__ == "__main__":
    unittest.main()
