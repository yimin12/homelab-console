"""电量 card on the 资源 page (topic "power"): how much power the homelab draws and where it could save.

No machine has a wall meter (no metering plugs, no UPS), so a physical machine's power is modelled:

    watts = idle + span × CPU use + GPU watts

`idle` and `span` (the extra draw at 100 % CPU) in PROFILES are estimates from the hardware
(homelab develop.md hosts table), not measurements; the GPU part is measured by nvidia-smi (board
power). Everything that uses a profile is labelled 估算 on the page. A passthrough GPU counts for
its physical host (media01's RTX 3060 sits in pve01).

Energy integrates hourly averages over the last 30 days (the Prometheus retention), times the share
of each hour the machine's exporter was up; a machine that is off draws nothing. Days are local days
in DASH_TZ. mbp is left out: it is the user's laptop, charged wherever they are.

Set POWER_PRICE (price per kWh) and POWER_CURRENCY to show the cost as well.
"""
import datetime
import os
import time

import contrib
import resources as R
from sources import CACHE, prom, prom_range

# name -> (idle W without GPU, extra W at 100 % CPU, what the estimate is for)
PROFILES = {
    "pve01": (30, 80, "i7-10700 台式机，含备份硬盘，不含 RTX 3060"),
    "pve02": (15, 60, "i9-12900HK 迷你主机"),
    "macmini": (7, 35, "Mac mini（Apple 芯片）"),
    "ubuntu-5090": (65, 190, "Ryzen 9 9950X、128G 内存，不含显卡"),
    "win-station": (55, 130, "Windows 台式机，不含 RTX 5080"),
}
GPU_HOST = {"media01": "pve01"}  # GPU exporter host -> the physical machine the card is in
GPU_HINT = {
    "media01": "Jellyfin 这 7 天没有用它转码。i7-10700 自带 UHD 630 核显也能硬件转码（QSV），"
               "改用核显后可以把这张卡拔掉。",
}
DAYS = 14  # daily bars on the card

UP_JOBS = 'job=~"pve-hosts|node-exporter|host-node.*|host-windows.*"'
H_CPU = (f'(1 - avg {R.BY} (rate(node_cpu_seconds_total{{mode="idle",{R.NODE_JOBS}}}[1h]))) or '
         f'(1 - avg {R.BY} (rate(windows_cpu_time_seconds_total{{mode="idle",{R.WIN_JOBS}}}[1h])))')
H_UP = f'avg {R.BY} (avg_over_time(up{{{UP_JOBS}}}[1h]))'
H_GPU = 'sum by (job, instance, host) (avg_over_time(nvidia_smi_power_draw_watts[1h]))'
NOW_CPU = f'({R.Q["cpu"]}) or ({R.Q["w_cpu"]})'
NOW_UP = f'max {R.BY} (up{{{UP_JOBS}}})'
NOW_GPU = 'sum by (job, instance, host) (nvidia_smi_power_draw_watts)'
GPU_WEEK = 'avg by (job, instance, host) (avg_over_time(nvidia_smi_{}[7d]))'
GOVERNOR = f'count by (job, instance, host, governor) (node_cpu_scaling_governor{{{R.NODE_JOBS}}} == 1)'


def physical(name):
    """The physical machine a series' machine name belongs to, if it is one we model."""
    name = GPU_HOST.get(name, name)
    return name if name in PROFILES else None


def watts(name, cpu, gpu):
    idle, span, _ = PROFILES[name]
    return idle + span * min(max(cpu or 0.0, 0.0), 1.0) + (gpu or 0.0)


def add(a, b):
    return a + b


def hourly(query, hours, combine=max):
    """{physical machine: {unix: value}}. Several series of one machine (two GPUs, two scrape jobs)
    are combined: summed for GPU watts, the larger one otherwise."""
    out = {}
    for r in prom_range(query, hours, 3600):
        name = physical(R.machine_of(r["metric"]) or "")
        if not name:
            continue
        row = out.setdefault(name, {})
        for ts, v in r["values"]:
            if v in ("NaN", "+Inf", "-Inf"):
                continue
            ts, v = int(ts), float(v)
            row[ts] = combine(row[ts], v) if ts in row else v
    return out


def instant(query, combine=max):
    out = {}
    for r in prom(query):
        name = physical(R.machine_of(r["metric"]) or "")
        if name:
            v = float(r["value"][1])
            out[name] = combine(out[name], v) if name in out else v
    return out


def energy(up, cpu, gpu, zone):
    """Hourly series -> {local day 'YYYY-MM-DD': {machine: kWh}}. A sample at t covers the hour before t."""
    out = {}
    for name in PROFILES:
        for ts, share in up.get(name, {}).items():
            if not share:
                continue
            w = watts(name, cpu.get(name, {}).get(ts), gpu.get(name, {}).get(ts))
            day = datetime.datetime.fromtimestamp(ts - 1800, zone).strftime("%Y-%m-%d")
            by = out.setdefault(day, {})
            by[name] = by.get(name, 0.0) + w * min(share, 1.0) / 1000
    return out


def week_stats(up, cpu, gpu, now):
    """Per machine over the last 7 days: share of hours up, mean CPU and watts while up, kWh."""
    since = now - 7 * 86400
    out = {}
    for name in PROFILES:
        hours = [(ts, s) for ts, s in up.get(name, {}).items() if ts > since]
        on = [(ts, s) for ts, s in hours if s]
        up_h = sum(s for _, s in on)
        cpus = [cpu.get(name, {}).get(ts) for ts, _ in on]
        cpus = [c for c in cpus if c is not None]
        w = [watts(name, cpu.get(name, {}).get(ts), gpu.get(name, {}).get(ts)) for ts, _ in on]
        out[name] = {"up_share": up_h / (7 * 24), "cpu": sum(cpus) / len(cpus) if cpus else None,
                     "w": sum(w) / len(w) if w else None, "kwh": sum(x * s for x, (_, s) in zip(w, on)) / 1000}
    return out


def tips(week, gpus, governors):
    """Rules over the last 7 days -> where power goes without doing work. Biggest saving first.

    gpus: [{host, machine, model, util, w}] (7-day means); governors: {machine: governor}."""
    out = []
    for g in gpus:
        if g["util"] is not None and g["util"] < 0.02 and (g["w"] or 0) >= 10 and week[g["machine"]]["up_share"] > 0.9:
            where = g["host"] if g["host"] == g["machine"] else f'{g["machine"]} 上 {g["host"]}'
            save = round(g["w"] * 8.76)
            out.append({"machine": g["machine"], "kind": "gpu", "save_kwh_year": save,
                        "text": f'{where} 的 {g["model"]} 7 天利用率 {g["util"] * 100:.0f}%，却一直耗 {g["w"]:.0f} W（实测），'
                                f'一年约 {save} kWh。' + GPU_HINT.get(g["host"], "不用时可以拔掉或关掉。")})
    for name, s in week.items():
        if governors.get(name) == "performance" and s["cpu"] is not None and s["cpu"] < 0.05:
            out.append({"machine": name, "kind": "governor", "save_kwh_year": None,
                        "text": f"{name} 的 CPU 调频是 performance，7 天平均 CPU 只有 {s['cpu'] * 100:.1f}%。"
                                "改成 powersave（amd-pstate-epp 下仍会按需升频）能降低空闲功耗。"})
        busy_gpu = any(g["machine"] == name and (g["util"] or 0) >= 0.03 for g in gpus)
        if R.MACHINES[name][2] and s["up_share"] >= 0.4 and s["cpu"] is not None and s["cpu"] < 0.03 and not busy_gpu:
            save = round(s["kwh"] * 365 / 7)
            out.append({"machine": name, "kind": "idle", "save_kwh_year": save,
                        "text": f"{name} 7 天里 {s['up_share'] * 100:.0f}% 的时间开着，CPU 平均 {s['cpu'] * 100:.1f}%，"
                                f"显卡也没在干活。不用时关机或睡眠，按估算一年最多省 {save} kWh。"})
    return sorted(out, key=lambda t: -(t["save_kwh_year"] or 0))


def load_history():
    hours = 24 * 30
    up, cpu, gpu = hourly(H_UP, hours), hourly(H_CPU, hours), hourly(H_GPU, hours, combine=add)
    return {"up": up, "cpu": cpu, "gpu": gpu}


def load_power():
    now = time.time()
    zone = contrib.tz()
    h = CACHE.get("power:hist", 600, load_history)
    if not h.get("ok"):
        raise RuntimeError("power history unavailable")
    up, cpu, gpu = h["up"], h["cpu"], h["gpu"]

    on, c_now, g_now = instant(NOW_UP), instant(NOW_CPU), instant(NOW_GPU, combine=add)
    machines = []
    for name, (idle, span, note) in PROFILES.items():
        state = "online" if on.get(name) == 1 else "offline"
        g = g_now.get(name) or 0.0
        est = watts(name, c_now.get(name), 0) if state == "online" else 0.0
        machines.append({"name": name, "state": state, "note": note, "cpu": c_now.get(name),
                         "est_w": round(est, 1), "gpu_w": round(g if state == "online" else 0.0, 1),
                         "w": round(est + (g if state == "online" else 0.0), 1)})

    days = energy(up, cpu, gpu, zone)
    today = datetime.datetime.fromtimestamp(now, zone).date()
    last = [(today - datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(DAYS - 1, -1, -1)]
    since = lambda n: (today - datetime.timedelta(days=n - 1)).strftime("%Y-%m-%d")
    total = lambda first: sum(sum(by.values()) for d, by in days.items() if d >= first)
    by30 = {}
    for by in days.values():
        for name, kwh in by.items():
            by30[name] = by30.get(name, 0.0) + kwh

    week = week_stats(up, cpu, gpu, now)
    models = {}
    for r in prom("nvidia_smi_gpu_info"):
        models[R.machine_of(r["metric"])] = r["metric"].get("name", "GPU").replace("NVIDIA GeForce ", "")
    util = {R.machine_of(r["metric"]): float(r["value"][1]) for r in prom(GPU_WEEK.format("utilization_gpu_ratio"))}
    gw = {R.machine_of(r["metric"]): float(r["value"][1]) for r in prom(GPU_WEEK.format("power_draw_watts"))}
    gpus = [{"host": host, "machine": physical(host), "model": models.get(host, "GPU"), "util": util.get(host), "w": gw.get(host)}
            for host in gw if physical(host)]
    governors = {}
    for r in prom(GOVERNOR):
        name = physical(R.machine_of(r["metric"]) or "")
        if name:
            governors[name] = r["metric"].get("governor")

    price = os.environ.get("POWER_PRICE")
    return {
        "now": {"w": round(sum(m["w"] for m in machines), 1), "machines": machines},
        "kwh": {"today": round(total(today.strftime("%Y-%m-%d")), 2), "d7": round(total(since(7)), 2),
                "d30": round(total("0000"), 2), "by_machine_30d": {k: round(v, 2) for k, v in by30.items()}},
        "days": [{"date": d[5:], "kwh": round(sum(days.get(d, {}).values()), 2),
                  "by": {k: round(v, 3) for k, v in days.get(d, {}).items()}} for d in last],
        "tips": tips(week, gpus, governors),
        "price": {"per_kwh": float(price), "currency": os.environ.get("POWER_CURRENCY", "$")} if price else None,
    }
