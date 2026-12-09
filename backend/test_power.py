"""电量 card (power.py): power model, hourly energy by local day, and the saving rules. No network."""
import datetime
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


if __name__ == "__main__":
    unittest.main()
