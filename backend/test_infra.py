"""Parsers behind the 基础设施 page (infra.py). No network."""
import unittest

import infra


class Parsers(unittest.TestCase):
    def test_downsample(self):
        self.assertEqual(infra.downsample([1, 2, 3], 5), [1, 2, 3])
        self.assertEqual(infra.downsample([1, 3, None, None, 5, 7], 3), [2.0, None, 6.0])

    def test_bucket_skips_incomplete_rows(self):
        data = [[60, 1, 1], [90, 3, 3], [120, None, 2], [130, 4, 4]]
        self.assertEqual(infra.bucket(data, 60, lambda c: sum(c)), {60: 4.0, 120: 8.0})

    def test_pve_shared_storage_once_and_templates_dropped(self):
        rows = [
            {"type": "node", "node": "pve01", "status": "online", "cpu": 0.1, "mem": 5, "maxmem": 10, "uptime": 9},
            {"type": "qemu", "node": "pve01", "vmid": 100, "name": "k8s01", "status": "running", "mem": 4, "maxmem": 8},
            {"type": "qemu", "node": "pve01", "vmid": 9000, "name": "tpl", "template": 1, "status": "stopped"},
            {"type": "storage", "node": "pve01", "storage": "pbs", "shared": 1, "disk": 1, "maxdisk": 4, "plugintype": "pbs"},
            {"type": "storage", "node": "pve02", "storage": "pbs", "shared": 1, "disk": 1, "maxdisk": 4, "plugintype": "pbs"},
            {"type": "storage", "node": "pve02", "storage": "local", "shared": 0, "disk": 2, "maxdisk": 3},
        ]
        out = infra.parse_pve(rows, {"pve01": {"cpu": [0.1], "mem": [0.5], "net": [1]}})
        self.assertEqual([g["name"] for g in out["guests"]], ["k8s01"])
        self.assertEqual(sorted(s["name"] for s in out["storages"]), ["local", "pbs"])
        pbs = next(s for s in out["storages"] if s["name"] == "pbs")
        self.assertEqual((pbs["nodes"], pbs["free"]), (["pve01", "pve02"], 3))
        self.assertEqual(out["nodes"][0]["history"]["cpu"], [0.1])

    def test_pvc_usage_only_for_own_filesystem(self):
        key_own, key_dir = ("a", "own"), ("a", "dir")
        out = infra.parse_pvcs({key_own: "longhorn", key_dir: "local-path"}, {key_own: 100, key_dir: 10},
                               {key_own: 40, key_dir: 900}, {key_own: 98, key_dir: 1000}, {key_own: "n1"})
        own = next(p for p in out if p["name"] == "own")
        d = next(p for p in out if p["name"] == "dir")
        self.assertEqual((own["used"], own["free"], own["shared"]), (40, 58, False))
        self.assertEqual((d["used"], d["shared"]), (None, True))

    def test_scrutiny_failed_first(self):
        summary = {"data": {"summary": {
            "a": {"device": {"device_name": "sda", "model_name": "ok", "device_status": 0, "capacity": 1}, "smart": {"temp": 30}},
            "b": {"device": {"device_name": "sdb", "model_name": "bad", "device_status": 2, "rotational_speed": 7200}, "smart": {"temp": 40, "power_on_hours": 5}},
        }}}
        out = infra.parse_scrutiny(summary)
        self.assertEqual([d["model"] for d in out], ["bad", "ok"])
        self.assertEqual((out[0]["type"], out[0]["hours"]), ("HDD", 5))

    def test_kuma_metrics(self):
        text = "\n".join([
            '# HELP monitor_status x',
            'monitor_status{monitor_id="1",monitor_name="Vault",monitor_type="http"} 1',
            'monitor_status{monitor_id="2",monitor_name="Down",monitor_type="http"} 0',
            'monitor_response_time{monitor_id="1",monitor_name="Vault",monitor_type="http"} 42.6',
            'monitor_cert_days_remaining{monitor_id="1",monitor_name="Vault",monitor_type="http"} 61',
        ])
        out = infra.parse_kuma(text)
        self.assertEqual(out[0]["name"], "Down")
        vault = out[1]
        self.assertEqual((vault["up"], vault["ms"], vault["cert_days"]), (True, 43, 61))


if __name__ == "__main__":
    unittest.main()
