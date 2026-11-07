"""资源 page model (resources.py): series -> machine names and the machine list. No network."""
import unittest

import resources as R


class Resources(unittest.TestCase):
    def test_machine_of(self):
        self.assertEqual(R.machine_of({"host": "orca01", "job": "host-node"}), "orca01")
        self.assertEqual(R.machine_of({"job": "pve-hosts", "instance": "pve02"}), "pve02")
        self.assertEqual(R.machine_of({"job": "node-exporter", "instance": "192.168.10.31:9100"}), "k8s02")
        self.assertIsNone(R.machine_of({"job": "node-exporter", "instance": "10.0.0.9:9100"}))

    def test_parse(self):
        v = {k: {} for k in R.Q}
        v["up"] = {"orca01": 1, "mbp": 0, "win-station": 1}
        v["cpu"] = {"orca01": 0.25}
        v["mem_used"], v["mem_total"] = {"orca01": 2.0}, {"orca01": 8.0}
        v["boot"] = {"orca01": 900.0}
        v["w_cpu"], v["w_mem_total"], v["w_boot"] = {"win-station": 0.5}, {"win-station": 64.0}, {"win-station": 0.0}
        guests = [{"name": "truenas", "status": "running", "cpu": 0.1, "maxcpu": 4, "mem": 1, "maxmem": 2, "uptime": 50},
                  {"name": "orca02", "status": "stopped", "cpu": 0, "maxcpu": 8, "mem": 0, "maxmem": 16}]
        rows = {m["name"]: m for m in R.parse_machines(v, {"win-station": [{"model": "RTX", "util": 0.3}]}, {}, guests, 1000)}
        self.assertEqual(list(rows), R.ORDER)
        o = rows["orca01"]
        self.assertEqual((o["state"], o["cpu"], o["uptime"], o["parent"]), ("online", 0.25, 100, "pve01"))
        self.assertEqual(rows["mbp"]["state"], "offline")
        self.assertTrue(rows["mbp"]["roaming"])
        w = rows["win-station"]
        self.assertEqual((w["os"], w["cpu"], w["mem_total"], len(w["gpus"])), ("windows", 0.5, 64.0, 1))
        t = rows["truenas"]
        self.assertEqual((t["source"], t["state"], t["cpu"], t["cores"]), ("proxmox", "online", 0.1, 4))
        self.assertEqual(rows["orca02"]["state"], "offline")  # stopped guest
        self.assertEqual(rows["kuma"]["state"], "unknown")    # no data at all


if __name__ == "__main__":
    unittest.main()
