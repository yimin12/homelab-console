"""电量 card (power.py): power model, hourly energy by local day, and the saving rules. No network."""
import datetime
import json
import unittest

import power as P

NY = datetime.timezone(datetime.timedelta(hours=-5))
DAY = 1_764_997_200  # 2025-12-06 00:00 at UTC-5


class Power(unittest.TestCase):
    def test_watts(self):
        idle, span, _ = P.PROFILES["pve02"]
        self.assertEqual(P.watts("pve02", 0, 0), idle)
        self.assertEqual(P.watts("pve02", 0.5, 10), idle + span / 2 + 10)
        self.assertEqual(P.watts("pve02", 7, None), idle + span)  # CPU share is clamped
        self.assertEqual(P.watts("pve02", None, None), idle)

    def test_passthrough_gpu_counts_for_its_host(self):
        self.assertEqual(P.physical("media01"), "pve01")
        self.assertEqual(P.physical("ubuntu-5090"), "ubuntu-5090")
        self.assertIsNone(P.physical("orca01"))  # a VM: its host's power already covers it
        self.assertIsNone(P.physical("mbp"))     # the laptop is not counted

    def test_energy_by_local_day(self):
        idle = P.PROFILES["pve02"][0]
        # hour samples at 01:00 and 02:00 on the 6th and at 00:00 on the 7th (covers 23:00-24:00 of the 6th)
        up = {"pve02": {DAY + 3600: 1, DAY + 7200: 0.5, DAY + 86400: 1, DAY + 86400 + 3600: 0}}
        got = P.energy(up, {}, {"pve02": {DAY + 3600: 20}}, NY)
        self.assertAlmostEqual(got["2025-12-06"]["pve02"], ((idle + 20) + idle * 0.5 + idle) / 1000)
        self.assertNotIn("2025-12-07", got)  # off for that hour

    def test_tips(self):
        now = DAY + 7 * 86400
        hours = [now - i * 3600 for i in range(7 * 24)]
        up = {"pve01": {t: 1 for t in hours}, "ubuntu-5090": {t: 1 for t in hours[:100]}}
        cpu = {"pve01": {t: 0.3 for t in hours}, "ubuntu-5090": {t: 0.01 for t in hours[:100]}}
        week = P.week_stats(up, cpu, {}, now)
        self.assertAlmostEqual(week["ubuntu-5090"]["up_share"], 100 / 168)
        self.assertEqual(week["pve02"]["up_share"], 0)
        gpus = [{"host": "media01", "machine": "pve01", "model": "RTX 3060", "util": 0.0, "w": 17.3},
                {"host": "win-station", "machine": "win-station", "model": "RTX 5080", "util": 0.0, "w": 40}]
        got = P.tips(week, gpus, {"ubuntu-5090": "performance", "pve01": "performance"})
        kinds = [(t["machine"], t["kind"]) for t in got]
        # idle roaming machine (biggest saving) first, then the idle GPU, then the governor without a number
        self.assertEqual(kinds, [("ubuntu-5090", "idle"), ("pve01", "gpu"), ("ubuntu-5090", "governor")])
        self.assertEqual(got[1]["save_kwh_year"], round(17.3 * 8.76))
        self.assertIn("pve01 上 media01 的 RTX 3060", got[1]["text"])
        # win-station was off all week: its idle GPU is not a tip; pve01 is busy: no governor tip
        self.assertNotIn(("win-station", "gpu"), kinds)
        self.assertNotIn(("pve01", "governor"), kinds)
        # a machine whose GPU is working is not idle
        busy = P.tips(week, [{"host": "ubuntu-5090", "machine": "ubuntu-5090", "model": "x", "util": 0.4, "w": 200}], {})
        self.assertEqual(busy, [])

    def test_history_queries_share_one_end(self):
        """energy() joins up, CPU and GPU by sample time: all three range queries must end together."""
        seen = []

        def fake_range(query, hours, step, end=None):
            seen.append(end)
            t = (end or 0) - 3600
            return [{"metric": {"job": "pve-hosts", "instance": "pve02"}, "values": [[t, "1"]]}]

        real, P.prom_range = P.prom_range, fake_range
        try:
            P.load_history(now=DAY + 0.9)
        finally:
            P.prom_range = real
        self.assertEqual(seen, [DAY] * 3)

    def test_tariff_backs_kwh_out_of_the_price(self):
        raw = json.dumps({"per_kwh": 0.25, "fixed": 10, "until": "2027-02-28", "note": "Demo Residential Plan",
                          "bill": {"start": "2026-10-04", "end": "2026-11-07", "amount": 170.00}})
        got = P.tariff(raw, datetime.date(2026, 11, 8))
        self.assertEqual((got["per_kwh"], got["source"], got["currency"], got["expired"]), (0.25, "tariff", "$", False))
        self.assertEqual(got["bill"]["days"], 34)
        self.assertTrue(got["bill"]["kwh_estimated"])
        self.assertAlmostEqual(got["bill"]["kwh"], round((170.00 - 10) / 0.25, 1))
        self.assertAlmostEqual(got["bill"]["avg_per_kwh"], round(170.00 / got["bill"]["kwh"], 4))
        self.assertTrue(P.tariff(raw, datetime.date(2027, 3, 1))["expired"])

    def test_tariff_backs_the_price_out_of_the_bill(self):
        raw = json.dumps({"per_kwh": 0.4, "fixed": 10, "bill": {"start": "2026-10-04", "end": "2026-11-07",
                                                                 "amount": 170.00, "kwh": 640}})
        got = P.tariff(raw, datetime.date(2026, 11, 8))
        self.assertEqual(got["source"], "bill")
        self.assertEqual(got["per_kwh"], round(160 / 640, 4))  # the bill wins over the tariff price
        self.assertFalse(got["bill"]["kwh_estimated"])
        self.assertIsNone(got["until"])

    def test_tariff_unset_or_broken(self):
        today = datetime.date(2026, 11, 8)
        for raw in (None, "", "not json", "[1]", '{"currency": "$"}', '{"per_kwh": 0}', '{"per_kwh": "x"}',
                    '{"per_kwh": 0.4, "until": "soon"}', '{"per_kwh": 0.4, "bill": {"start": "2026-10-04"}}'):
            self.assertIsNone(P.tariff(raw, today), raw)
        # no tariff price but a bill with kWh: still a price
        self.assertEqual(P.tariff('{"bill": {"start": "2026-11-01", "end": "2026-12-01", "amount": 40, "kwh": 100}}',
                                  today)["per_kwh"], 0.4)

    def test_estimate(self):
        today = datetime.date(2026, 11, 8)
        price = P.tariff(json.dumps({"per_kwh": 0.25, "fixed": 10, "bill": {
            "start": "2026-10-04", "end": "2026-11-07", "amount": 170}}), today)  # 640 kWh
        days = {}
        for i in range(0, 31):  # 2026-10-09 (cut off by retention) .. today
            d = (today - datetime.timedelta(days=30 - i)).isoformat()
            days[d] = {"pve01": 2.0, "pve02": 1.0}
        days["2026-10-09"] = {"pve01": 0.1}   # the partial first day is left out of the share
        days["2026-11-08"] = {"pve01": 0.2}   # today is not over: left out of the daily mean
        got = P.estimate(days, today, price)
        self.assertEqual(got["day_kwh"], 3.0)
        self.assertEqual(got["month_kwh"], 91.2)
        self.assertEqual(got["month_cost"], 22.8)
        self.assertEqual(got["bill_days_covered"], 29)  # 10-10 .. 11-07
        self.assertEqual(got["bill_share"], round(3.0 * 34 / 640, 3))
        # a missing day counts as nothing used that day
        del days["2026-11-07"]
        self.assertEqual(P.estimate(days, today, price)["day_kwh"], round(18 / 7, 2))
        self.assertIsNone(P.estimate({}, today, price))
        no_bill = P.tariff('{"per_kwh": 0.5}', today)
        self.assertIsNone(P.estimate(days, today, no_bill)["bill_share"])


if __name__ == "__main__":
    unittest.main()
