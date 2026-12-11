"""The AI page's quota card (sources.load_ai, "limits"): one entry per tool, newest reading, fixed order."""
import time
import unittest
from unittest import mock

import sources


def series(*rows):
    return [{"metric": m, "value": [0, str(v)]} for m, v in rows]


def fake_prom(now, tools):
    data = {"ai_usage_up": series(*[({"node": n}, 1) for n in {n for _, n, _ in tools}])}
    seen, used, resets = [], [], []
    for tool, node, at in tools:
        seen.append(({"node": node, "tool": tool}, at))
        for w, pct, r in (("5h", 40.0, now + 3600), ("week", 15.0, now + 86400)):
            used.append(({"node": node, "tool": tool, "window": w}, pct))
            resets.append(({"node": node, "tool": tool, "window": w}, r))
    data["ai_usage_limit_observed_timestamp_seconds"] = series(*seen)
    data["ai_usage_limit_used_percent"] = series(*used)
    data["ai_usage_limit_resets_timestamp_seconds"] = series(*resets)
    return lambda q: data.get(q, [])


class Quota(unittest.TestCase):
    def limits(self, tools):
        with mock.patch.object(sources, "prom", fake_prom(time.time(), tools)):
            return sources.load_ai()["limits"]

    def test_claude_codex_antigravity_in_that_order(self):
        now = time.time()
        got = self.limits([("antigravity", "mbp", now), ("codex", "macmini", now), ("claude", "mbp", now)])
        self.assertEqual([x["tool"] for x in got], ["claude", "codex", "antigravity"])

    def test_antigravity_reading_keeps_both_windows(self):
        now = time.time()
        (x,) = self.limits([("antigravity", "mbp", now - 120)])
        self.assertEqual(x["node"], "mbp")
        self.assertEqual({k: v["used"] for k, v in x["windows"].items()}, {"5h": 40.0, "week": 15.0})

    def test_unknown_tools_follow_by_name(self):
        now = time.time()
        got = self.limits([("zed", "mbp", now), ("antigravity", "mbp", now), ("amp", "mbp", now), ("claude", "mbp", now)])
        self.assertEqual([x["tool"] for x in got], ["claude", "antigravity", "amp", "zed"])


if __name__ == "__main__":
    unittest.main()
