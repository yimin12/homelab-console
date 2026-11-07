"""资源 page: every machine in one model, from Prometheus (homelab develop.md 18) plus the Proxmox API.

Topic "resources" (load_resources): per machine CPU, memory, root disk, network, GPU and uptime with
24-hour sparklines, arranged as physical hosts with their VMs/LXCs. GET /api/host/<name>
(load_host): seven-day curves, every filesystem and NIC, temperatures, the top processes, and what
runs on the machine (guests, pods, AI sessions).

The exporters differ by OS, so each metric has a Linux/macOS (node_exporter) and a Windows
(windows_exporter) query; every series is mapped to a machine name by machine_of(). TrueNAS has no
exporter (an appliance): its numbers come from its VM in the Proxmox API.
"""
import time

import infra
import sources
from sources import CACHE, prom, prom_range

# Machine inventory: name -> (kind, parent, may be off). kind: physical | vm | lxc.
MACHINES = {
    "pve01": ("physical", None, False), "pve02": ("physical", None, False),
    "macmini": ("physical", None, False), "mbp": ("physical", None, True),
    "ubuntu-5090": ("physical", None, True), "win-station": ("physical", None, True),
    "k8s01": ("vm", "pve01", False), "media01": ("vm", "pve01", False), "orca01": ("vm", "pve01", False),
    "pbs": ("lxc", "pve01", False), "scrutiny": ("lxc", "pve01", False), "kuma": ("lxc", "pve01", False),
    "glances": ("lxc", "pve01", False),
    "k8s02": ("vm", "pve02", False), "truenas": ("vm", "pve02", False), "orca02": ("vm", "pve02", False),
    "k8s03macmini": ("vm", "macmini", False),
}
ORDER = list(MACHINES)
# Series without a host label: the k3s node-exporter DaemonSet (by IP) and the pve-hosts job.
NODE_IPS = {"192.168.10.30": "k8s01", "192.168.10.31": "k8s02", "192.168.10.32": "k8s03macmini", "192.168.10.61": "ubuntu-5090"}
PVE_GUESTS = {"truenas": "truenas"}  # machines whose numbers come from their Proxmox guest
K8S_NODES = {"k8s01", "k8s02", "k8s03macmini", "ubuntu-5090"}
AI_NODES = {"mbp", "macmini", "orca01", "orca02", "ubuntu-5090", "win-station"}

NODE_JOBS = 'job=~"pve-hosts|node-exporter|host-node.*"'
WIN_JOBS = 'job=~"host-windows.*"'
# Virtual and tunnel interfaces carry the same bytes again (bridges, veths, CNI, Tailscale, macOS
# helper interfaces); only physical-ish NICs are summed.
NIC_SKIP = ('device!~"lo.*|vmenet.*|veth.*|cali.*|flannel.*|cni.*|docker.*|br-.*|tap.*|fw.*|vmbr.*|bond.*|tailscale.*|utun.*|'
            'ztunnel.*|istio.*|kube-ipvs.*|virbr.*|gif.*|stf.*|anpi.*|awdl.*|llw.*|ap\\\\d.*|bridge.*|nodelocaldns.*"')
ROOT_FS = 'mountpoint=~"/|/System/Volumes/Data",fstype!~"tmpfs|overlay|squashfs"'
BY = "by (job, instance, host)"

Q = {
    "cpu": f'1 - avg {BY} (rate(node_cpu_seconds_total{{mode="idle",{NODE_JOBS}}}[3m]))',
    "cores": f'count {BY} (node_cpu_seconds_total{{mode="idle",{NODE_JOBS}}})',
    "mem_total": f'node_memory_MemTotal_bytes{{{NODE_JOBS}}} or node_memory_total_bytes{{{NODE_JOBS}}}',
    # Linux: total - available. macOS has no MemAvailable: used = active + wired + compressed.
    "mem_used": (f'(node_memory_MemTotal_bytes{{{NODE_JOBS}}} - node_memory_MemAvailable_bytes{{{NODE_JOBS}}}) or '
                 f'(node_memory_active_bytes{{{NODE_JOBS}}} + node_memory_wired_bytes{{{NODE_JOBS}}} + node_memory_compressed_bytes{{{NODE_JOBS}}})'),
    "disk_total": f'max {BY} (node_filesystem_size_bytes{{{ROOT_FS},{NODE_JOBS}}})',
    "disk_used": f'max {BY} (node_filesystem_size_bytes{{{ROOT_FS},{NODE_JOBS}}} - node_filesystem_avail_bytes{{{ROOT_FS},{NODE_JOBS}}})',
    "rx": f'sum {BY} (rate(node_network_receive_bytes_total{{{NIC_SKIP},{NODE_JOBS}}}[3m]))',
    "tx": f'sum {BY} (rate(node_network_transmit_bytes_total{{{NIC_SKIP},{NODE_JOBS}}}[3m]))',
    "boot": f'node_boot_time_seconds{{{NODE_JOBS}}}',
    "up": f'up{{job=~"pve-hosts|node-exporter|host-node.*|host-windows.*"}}',
    # Windows (windows_exporter)
    "w_cpu": f'1 - avg {BY} (rate(windows_cpu_time_seconds_total{{mode="idle",{WIN_JOBS}}}[3m]))',
    "w_cores": f'count {BY} (windows_cpu_time_seconds_total{{mode="idle",{WIN_JOBS}}})',
    "w_mem_total": f'windows_memory_physical_total_bytes{{{WIN_JOBS}}}',
    "w_mem_used": f'windows_memory_physical_total_bytes{{{WIN_JOBS}}} - windows_memory_available_bytes{{{WIN_JOBS}}}',
    "w_disk_total": f'windows_logical_disk_size_bytes{{volume="C:",{WIN_JOBS}}}',
    "w_disk_used": f'windows_logical_disk_size_bytes{{volume="C:",{WIN_JOBS}}} - windows_logical_disk_free_bytes{{volume="C:",{WIN_JOBS}}}',
    "w_rx": f'sum {BY} (rate(windows_net_bytes_received_total{{{WIN_JOBS}}}[3m]))',
    "w_tx": f'sum {BY} (rate(windows_net_bytes_sent_total{{{WIN_JOBS}}}[3m]))',
    "w_boot": f'windows_system_boot_time_timestamp{{{WIN_JOBS}}}',
}
GPU_Q = {
    "util": "nvidia_smi_utilization_gpu_ratio", "mem_used": "nvidia_smi_memory_used_bytes",
    "mem_total": "nvidia_smi_memory_total_bytes", "temp": "nvidia_smi_temperature_gpu",
    "power": "nvidia_smi_power_draw_watts", "info": "nvidia_smi_gpu_info",
}
SPARK = {  # 24 hours, one point per 15 minutes
    "cpu": f'({Q["cpu"]}) or ({Q["w_cpu"]})',
    "mem": f'(({Q["mem_used"]}) / ({Q["mem_total"]})) or (({Q["w_mem_used"]}) / ({Q["w_mem_total"]}))',
}


def machine_of(m):
    """Machine name for a series' labels, or None for series that are not a machine."""
    if m.get("host"):
        return m["host"]
    if m.get("job") == "pve-hosts":
        return m.get("instance")
    return NODE_IPS.get((m.get("instance") or "").split(":")[0])


def by_machine(query):
    out = {}
    for r in prom(query):
        name = machine_of(r["metric"])
        if name:
            out[name] = float(r["value"][1])
    return out


def series_by_machine(query, hours, step):
    out = {}
    for r in prom_range(query, hours, step):
        name = machine_of(r["metric"])
        if name:
            out[name] = [None if v in ("NaN", "+Inf", "-Inf") else round(float(v), 4) for _, v in r["values"]]
    return out


def gpus():
    vals = {k: {} for k in GPU_Q}
    for key, q in GPU_Q.items():
        for r in prom(q):
            name = machine_of(r["metric"])
            if not name:
                continue
            uuid = r["metric"].get("uuid", "")
            vals[key][(name, uuid)] = r["metric"].get("name", "") if key == "info" else float(r["value"][1])
    out = {}
    for (name, uuid), util in vals["util"].items():
        k = (name, uuid)
        out.setdefault(name, []).append({
            "model": vals["info"].get(k) or "GPU", "util": round(util, 4),
            "mem_used": vals["mem_used"].get(k), "mem_total": vals["mem_total"].get(k),
            "temp": vals["temp"].get(k), "power": vals["power"].get(k)})
    return out


def _guests():
    got = CACHE.get("infra:pve", 25, infra.load_pve_cluster)
    return got.get("guests", []) if got.get("ok") else []


def parse_machines(v, gpu, spark, guests, now):
    """Assemble the machine list from per-metric dicts (machine -> value). Pure, for tests."""
    pve = {g["name"]: g for g in guests}
    out = []
    for name in ORDER:
        kind, parent, roaming = MACHINES[name]
        win = name in v.get("w_cpu", {}) or name in v.get("w_mem_total", {})
        p = "w_" if win else ""
        up = v.get("up", {}).get(name)
        row = {"name": name, "kind": kind, "parent": parent, "roaming": roaming, "os": "windows" if win else "",
               "cpu": v.get(p + "cpu", {}).get(name), "cores": v.get(p + "cores", {}).get(name),
               "mem_used": v.get(p + "mem_used", {}).get(name), "mem_total": v.get(p + "mem_total", {}).get(name),
               "disk_used": v.get(p + "disk_used", {}).get(name), "disk_total": v.get(p + "disk_total", {}).get(name),
               "rx": v.get(p + "rx", {}).get(name), "tx": v.get(p + "tx", {}).get(name),
               "uptime": int(now - v[p + "boot"][name]) if name in v.get(p + "boot", {}) else None,
               "gpus": gpu.get(name, []), "spark": {k: spark.get(k, {}).get(name, []) for k in ("cpu", "mem")},
               "source": "prometheus"}
        if name in PVE_GUESTS:  # no exporter: numbers from its Proxmox guest
            g = pve.get(PVE_GUESTS[name]) or {}
            up = 1 if g.get("status") == "running" else (0 if g else None)
            row.update(cpu=g.get("cpu"), cores=g.get("maxcpu"), mem_used=g.get("mem"), mem_total=g.get("maxmem"),
                       uptime=g.get("uptime") or None, source="proxmox")
        if up is None and row["cpu"] is None:
            state = "unknown"
        elif up == 0 or (up is None and row["cpu"] is None):
            state = "offline"
        else:
            state = "online"
        row["state"] = state
        if parent and pve.get(name) and pve[name].get("status") not in (None, "running"):
            row["state"] = "offline"  # a stopped guest
        out.append(row)
    return out


def load_resources():
    now = time.time()
    v = {k: by_machine(q) for k, q in Q.items()}
    spark = {k: series_by_machine(q, 24, 900) for k, q in SPARK.items()}
    machines = parse_machines(v, gpus(), spark, _guests(), now)
    on = [m for m in machines if m["state"] == "online"]
    total = lambda k: sum(m[k] or 0 for m in on if m["kind"] == "physical")
    return {"machines": machines,
            "summary": {"online": len(on), "total": len(machines),
                        "cores": int(total("cores")), "mem_used": total("mem_used"), "mem_total": total("mem_total"),
                        "gpus": sum(len(m["gpus"]) for m in on)}}


# ---------------------------------------------------------------- one machine in detail

def _sel(name):
    """PromQL label selector for one machine's node/windows series."""
    for ip, n in NODE_IPS.items():
        if n == name:
            return f'instance="{ip}:9100"'
    if name in ("pve01", "pve02"):
        return f'job="pve-hosts",instance="{name}"'
    return f'host="{name}"'


def nics(rx, tx):
    """NICs that carry traffic, busiest first (dict keys dedupe series seen under two scrape jobs)."""
    rows = [{"name": k, "rx": rx[k], "tx": tx.get(k, 0)} for k in rx if rx[k] + tx.get(k, 0) > 50]
    return sorted(rows, key=lambda n: -(n["rx"] + n["tx"]))[:6]


def load_host(name):
    if name not in MACHINES:
        raise KeyError(name)
    sel = _sel(name)
    win = bool(prom(f'windows_os_info{{{sel}}}'))
    out = {"name": name, "kind": MACHINES[name][0], "parent": MACHINES[name][1]}

    def rng(q, step=3600, hours=168):
        rows = prom_range(q, hours, step)
        return [None if v in ("NaN", "+Inf", "-Inf") else round(float(v), 4) for _, v in rows[0]["values"]] if rows else []

    if win:
        out["week"] = {"cpu": rng(f'1 - avg(rate(windows_cpu_time_seconds_total{{mode="idle",{sel}}}[1h]))'),
                       "mem": rng(f'1 - windows_memory_available_bytes{{{sel}}} / windows_memory_physical_total_bytes{{{sel}}}'),
                       "net": rng(f'sum(rate(windows_net_bytes_received_total{{{sel}}}[1h]) + rate(windows_net_bytes_sent_total{{{sel}}}[1h]))')}
        size = {r["metric"].get("volume"): float(r["value"][1]) for r in prom(f'windows_logical_disk_size_bytes{{{sel},volume!~"HarddiskVolume.*"}}')}
        free = {r["metric"].get("volume"): float(r["value"][1]) for r in prom(f'windows_logical_disk_free_bytes{{{sel},volume!~"HarddiskVolume.*"}}')}
        out["disks"] = sorted(({"mount": k, "total": t, "used": t - free.get(k, 0)} for k, t in size.items() if t > 0), key=lambda d: d["mount"])
        rx = {r["metric"].get("nic"): float(r["value"][1]) for r in prom(f'rate(windows_net_bytes_received_total{{{sel}}}[3m])')}
        tx = {r["metric"].get("nic"): float(r["value"][1]) for r in prom(f'rate(windows_net_bytes_sent_total{{{sel}}}[3m])')}
        out["nics"] = nics(rx, tx)
        out["temps"], out["processes"] = [], []
    else:
        mem = (f'(1 - node_memory_MemAvailable_bytes{{{sel}}} / node_memory_MemTotal_bytes{{{sel}}}) or '
               f'((node_memory_active_bytes{{{sel}}} + node_memory_wired_bytes{{{sel}}} + node_memory_compressed_bytes{{{sel}}}) / node_memory_total_bytes{{{sel}}})')
        out["week"] = {"cpu": rng(f'1 - avg(rate(node_cpu_seconds_total{{mode="idle",{sel}}}[1h]))'),
                       "mem": rng(mem),
                       "net": rng(f'sum(rate(node_network_receive_bytes_total{{{NIC_SKIP},{sel}}}[1h]) + rate(node_network_transmit_bytes_total{{{NIC_SKIP},{sel}}}[1h]))')}
        fs = 'fstype!~"tmpfs|overlay|squashfs|devtmpfs|autofs|nsfs|fuse.*|ramfs|efivarfs",mountpoint!~"/run.*|/boot.*|/var/lib/kubelet.*|/System/Volumes/(VM|Preboot|Update|xarts|iSCPreboot|Hardware)"'
        size = {r["metric"].get("mountpoint"): float(r["value"][1]) for r in prom(f'node_filesystem_size_bytes{{{fs},{sel}}}')}
        avail = {r["metric"].get("mountpoint"): float(r["value"][1]) for r in prom(f'node_filesystem_avail_bytes{{{fs},{sel}}}')}
        out["disks"] = sorted(({"mount": k, "total": t, "used": t - avail.get(k, 0)} for k, t in size.items() if t > 0),
                              key=lambda d: -d["total"])[:12]
        rx = {r["metric"].get("device"): float(r["value"][1]) for r in prom(f'rate(node_network_receive_bytes_total{{{NIC_SKIP},{sel}}}[3m])')}
        tx = {r["metric"].get("device"): float(r["value"][1]) for r in prom(f'rate(node_network_transmit_bytes_total{{{NIC_SKIP},{sel}}}[3m])')}
        out["nics"] = nics(rx, tx)
        temps = prom(f'max by (chip, sensor) (node_hwmon_temp_celsius{{{sel}}})') or prom(f'node_thermal_zone_temp{{{sel}}}')
        out["temps"] = sorted(({"name": (r["metric"].get("chip", "") + " " + r["metric"].get("sensor", r["metric"].get("type", ""))).strip(),
                                "c": round(float(r["value"][1]), 1)} for r in temps), key=lambda t: -t["c"])[:8]
        psel = f'host="{name}"'
        cpu = prom(f'topk(10, sum by (groupname) (rate(namedprocess_namegroup_cpu_seconds_total{{{psel}}}[3m])))')
        rss = {r["metric"].get("groupname"): float(r["value"][1])
               for r in prom(f'namedprocess_namegroup_memory_bytes{{{psel},memtype="resident"}}')}
        out["processes"] = [{"name": r["metric"].get("groupname"), "cpu": round(float(r["value"][1]), 4),
                             "rss": rss.get(r["metric"].get("groupname"))} for r in cpu]
    out["gpus"] = gpus().get(name, [])
    out["guests"] = [{"name": g["name"], "type": g["type"], "status": g["status"], "cpu": g["cpu"],
                      "mem": g["mem"], "maxmem": g["maxmem"]} for g in _guests() if g.get("node") == name]
    out["pods"] = []
    if name in K8S_NODES:
        cpu = {(r["metric"].get("namespace"), r["metric"].get("pod")): float(r["value"][1])
               for r in prom(f'sum by (namespace, pod) (rate(container_cpu_usage_seconds_total{{node="{name}",container!=""}}[3m]))')}
        out["pods"] = sorted(({"namespace": r["metric"].get("namespace"), "pod": r["metric"].get("pod"),
                               "cpu": round(cpu.get((r["metric"].get("namespace"), r["metric"].get("pod")), 0), 4)}
                              for r in prom(f'kube_pod_info{{node="{name}"}}')), key=lambda p: -p["cpu"])[:15]
    out["ai"] = []
    if name in AI_NODES:
        live = CACHE.get("ailive", 10, sources.load_ai_live)
        for n in live.get("nodes", []) if live.get("ok") else []:
            if n["node"] == name:
                out["ai"] = n["sessions"]
    return out
