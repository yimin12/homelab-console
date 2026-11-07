"""ai_live parser (sources.parse_ai_live). No network."""
import unittest

import sources


def sess(node, state, last, **kw):
    return ({"node": node, "tool": kw.get("tool", "claude"), "id": kw.get("id", "abc"), "project": kw.get("project", "p"),
             "title": kw.get("title", ""), "state": state}, last)


class AiLive(unittest.TestCase):
    NOW = 1_000_000

    def parse(self, up, sessions, polled=None):
        polled = polled or [(n, self.NOW - 30) for n, _ in up]
        return sources.parse_ai_live(up, polled, sessions, self.NOW)

    def test_states(self):
        d = self.parse([("a", 1), ("b", 1), ("c", 0)],
                       [sess("a", "running", 10), sess("a", "idle", 20), sess("b", "idle", 5)])
        by = {r["node"]: r for r in d["nodes"]}
        self.assertEqual(by["a"]["state"], "running")
        self.assertEqual((by["a"]["running"], by["a"]["idle"], by["a"]["last"]), (1, 1, 20))
        self.assertEqual(by["a"]["sessions"][0]["state"], "running")  # running first
        self.assertEqual(by["b"]["state"], "idle")
        self.assertEqual(by["c"]["state"], "offline")
        self.assertEqual([r["node"] for r in d["nodes"]], ["a", "b", "c"])
        self.assertEqual((d["running"], d["busy_nodes"]), (1, 1))

    def test_background(self):
        d = self.parse([("a", 1), ("b", 1)], [sess("a", "background", 10), sess("a", "idle", 20),
                                              sess("b", "background", 1), sess("b", "running", 2)])
        by = {r["node"]: r for r in d["nodes"]}
        self.assertEqual(by["a"]["state"], "background")
        self.assertEqual(by["a"]["sessions"][0]["state"], "background")
        self.assertEqual(by["b"]["state"], "running")  # running wins
        self.assertEqual([r["node"] for r in d["nodes"]], ["b", "a"])
        self.assertEqual((d["running"], d["background"], d["busy_nodes"]), (1, 2, 1))

    def test_stale_poll_is_unknown(self):
        d = self.parse([("a", 1)], [sess("a", "running", 10)], polled=[("a", self.NOW - 900)])
        self.assertEqual(d["nodes"][0]["state"], "unknown")
        self.assertEqual(d["running"], 0)

    def test_unknown_node_and_state_ignored(self):
        d = self.parse([("a", 1)], [sess("zz", "running", 1), sess("a", "weird", 3)])
        self.assertEqual(d["nodes"][0]["state"], "idle")
        self.assertEqual(d["nodes"][0]["idle"], 1)


if __name__ == "__main__":
    unittest.main()
