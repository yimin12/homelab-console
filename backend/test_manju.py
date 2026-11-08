"""manju.py: status.json validation, freshness and the filehub request. No network."""
import io
import json
import unittest

import manju


class Shape(unittest.TestCase):
    def test_fresh(self):
        d = manju.shape({"v": 1, "ok": True, "generated": 1000, "host": "orca02", "collect_ms": 30, "current": {"id": "r5"},
                         "comfy": {"ok": True}, "procs": [], "series": [], "rounds": [], "extra": "dropped"}, 1010)
        self.assertEqual(d["collector"]["ok"], True)
        self.assertEqual(d["collector"]["age"], 10)
        self.assertEqual(d["current"]["id"], "r5")
        self.assertNotIn("extra", d)

    def test_stale(self):
        d = manju.shape({"v": 1, "ok": True, "generated": 1000}, 1000 + manju.STALE_S + 1)
        self.assertFalse(d["collector"]["ok"])

    def test_collector_error(self):
        d = manju.shape({"v": 1, "ok": False, "generated": 1000, "error": "OSError: x"}, 1005)
        self.assertEqual(d, {"collector": {"ok": False, "age": 5, "error": "OSError: x"}})

    def test_rejects_other_files(self):
        for bad in ([], {"v": 2}, {"ok": True}):
            with self.assertRaises(ValueError):
                manju.shape(bad, 0)


class Fetch(unittest.TestCase):
    def test_request(self):
        seen = {}

        def opener(req, timeout):
            seen["url"], seen["user"] = req.full_url, req.get_header("X-filehub-user")
            return io.BytesIO(json.dumps({"v": 1}).encode())

        self.assertEqual(manju.fetch_status(opener), {"v": 1})
        self.assertIn("/file?s=orca02-home&p=manju-monitor%2Fstatus.json", seen["url"])
        self.assertEqual(seen["user"], "dashboard:manju")

    def test_too_large(self):
        with self.assertRaises(ValueError):
            manju.fetch_status(lambda req, timeout: io.BytesIO(b" " * (manju.MAX_BYTES + 1)))


if __name__ == "__main__":
    unittest.main()
