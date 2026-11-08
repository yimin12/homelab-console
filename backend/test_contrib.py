import datetime
import unittest
import zoneinfo

import contrib

NY = zoneinfo.ZoneInfo("America/New_York")


def at(y, m, d, h=12, mi=0):
    return int(datetime.datetime(y, m, d, h, mi, tzinfo=NY).timestamp())


class Contrib(unittest.TestCase):
    now = at(2026, 11, 8, 15)  # a Sunday

    def test_grid_starts_on_sunday_53_weeks_back(self):
        s = contrib.grid_start(datetime.date(2026, 11, 8))
        self.assertEqual(s.weekday(), 6)
        self.assertEqual((datetime.date(2026, 11, 8) - s).days, 52 * 7)
        s = contrib.grid_start(datetime.date(2026, 11, 7))  # Saturday: its week began on 11-01
        self.assertEqual(s, datetime.date(2026, 11, 1) - datetime.timedelta(weeks=52))

    def test_counts_by_local_day_and_repo_skipping_deploys(self):
        out = contrib.count({
            "a": [(at(2026, 11, 7, 23, 30), "feat: x"), (at(2026, 11, 8, 0, 30), "fix: y"),
                  (at(2026, 11, 8, 1), "Deploy sha-abcdef1")],
            "b": [(at(2026, 11, 8, 9), "docs"), (None, "no date")],
        }, self.now, NY)
        days = {d["d"]: d for d in out["days"]}
        self.assertEqual(days["2026-11-07"]["n"], 1)  # 23:30 local stays on the 7th
        self.assertEqual(days["2026-11-08"], {"d": "2026-11-08", "n": 2, "r": {"a": 1, "b": 1}})
        self.assertEqual(out["today"], "2026-11-08")
        self.assertEqual(sum(out["hours"]), 3)
        self.assertEqual(out["hours"][23], 1)
        self.assertEqual(out["hours"][0], 1)
        self.assertEqual(out["hours"][9], 1)

    def test_ignores_days_outside_the_grid(self):
        out = contrib.count({"a": [(at(2025, 1, 1), "old"), (at(2026, 11, 9), "future")]}, self.now, NY)
        self.assertEqual(out["days"], [])
        self.assertEqual(sum(out["hours"]), 0)

    def test_hours_only_last_30_days(self):
        out = contrib.count({"a": [(at(2026, 9, 1, 10), "old but in grid")]}, self.now, NY)
        self.assertEqual(len(out["days"]), 1)
        self.assertEqual(sum(out["hours"]), 0)


if __name__ == "__main__":
    unittest.main()
