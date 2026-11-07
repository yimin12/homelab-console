"""Data for the 基础设施 page: Proxmox cluster and PBS ("pve"), TrueNAS ("nas", ported from the old
TrueNAS panel, homelab k3s/platform/74-nas-panel.yaml), Kubernetes storage ("storage") and disk/DNS/
uptime health ("health"). Each section is cached on its own and fails on its own: a broken part is
returned as {"error": ...} next to the parts that worked. Credentials come from the environment
(Secret dashboard/integrations), same as integrations.py. Prints nothing secret.
"""
import time
import urllib.parse

import integrations as I
import sources


def _part(fn):
    try:
        return fn()
    except I.Missing as err:
        return {"error": f"未配置凭据 {err}"}
    except Exception as err:  # one source failing must not hide the rest of the page
        print("infra:", fn.__name__, type(err).__name__, str(err)[:200], flush=True)
        return {"error": "暂时取不到数据"}


def downsample(values, n):
    """Average consecutive points so a long series fits n buckets (None-aware)."""
    if len(values) <= n:
        return values
    size = len(values) / n
    out = []
    for i in range(n):
        chunk = [v for v in values[int(i * size):int((i + 1) * size)] if v is not None]
        out.append(round(sum(chunk) / len(chunk), 4) if chunk else None)
    return out


# ---------------------------------------------------------------- Proxmox and PBS

def _pve_auth():
    return {"Authorization": f"PVEAPIToken={I.env('PVE_TOKEN_ID')}={I.env('PVE_TOKEN_SECRET')}"}


def _pve_rrd(node):
    def load():
        rows = I.req(I.URL["pve"] + f"/api2/json/nodes/{urllib.parse.quote(node)}/rrddata?timeframe=day&cf=AVERAGE",
                     _pve_auth())["data"]
        cpu = [r.get("cpu") for r in rows]
        mem = [(r["memused"] / r["memtotal"]) if r.get("memused") is not None and r.get("memtotal") else None for r in rows]
        net = [((r.get("netin") or 0) + (r.get("netout") or 0)) if r.get("netin") is not None else None for r in rows]
        return {"cpu": downsample(cpu, 72), "mem": downsample(mem, 72), "net": downsample(net, 72)}
    return load


def parse_pve(rows, rrd):
    nodes, guests, storages = [], [], {}
    for r in rows:
        t = r.get("type")
        if t == "node":
            hist = rrd.get(r["node"]) or {}
            nodes.append({"name": r["node"], "status": r.get("status"), "cpu": round(r.get("cpu") or 0, 4),
                          "mem": r.get("mem") or 0, "maxmem": r.get("maxmem") or 0, "maxcpu": r.get("maxcpu"),
                          "disk": r.get("disk") or 0, "maxdisk": r.get("maxdisk") or 0, "uptime": r.get("uptime") or 0,
                          "history": {k: hist.get(k) or [] for k in ("cpu", "mem", "net")}})
        elif t in ("qemu", "lxc") and not r.get("template"):
            guests.append({"vmid": r.get("vmid"), "name": r.get("name") or str(r.get("vmid")), "type": "VM" if t == "qemu" else "LXC",
                           "node": r.get("node"), "status": r.get("status"), "cpu": round(r.get("cpu") or 0, 4),
                           "maxcpu": r.get("maxcpu"), "mem": r.get("mem") or 0, "maxmem": r.get("maxmem") or 0,
                           "disk": r.get("disk") or 0, "maxdisk": r.get("maxdisk") or 0, "uptime": r.get("uptime") or 0})
        elif t == "storage" and r.get("maxdisk"):
            # A shared storage appears once per node with the same numbers: show it once.
            key = r["storage"] if r.get("shared") else f"{r['storage']}@{r.get('node')}"
            s = storages.setdefault(key, {"name": r["storage"], "type": r.get("plugintype"), "shared": bool(r.get("shared")),
                                          "content": r.get("content", ""), "used": r.get("disk") or 0,
                                          "total": r.get("maxdisk") or 0, "status": r.get("status"), "nodes": []})
            s["nodes"].append(r.get("node"))
    nodes.sort(key=lambda n: n["name"])
    guests.sort(key=lambda g: (g["status"] != "running", -g["mem"]))
    st = sorted(storages.values(), key=lambda s: -s["total"])
    for s in st:
        s["free"] = max(0, s["total"] - s["used"])
    return {"nodes": nodes, "guests": guests, "storages": st}


def load_pve_cluster():
    rows = I.req(I.URL["pve"] + "/api2/json/cluster/resources", _pve_auth())["data"]
    names = [r["node"] for r in rows if r.get("type") == "node" and r.get("status") == "online"]
    rrd = {}
    for n in names:
        got = sources.CACHE.get(f"infra:rrd:{n}", 120, _pve_rrd(n))
        if got.get("ok"):
            rrd[n] = got
    return parse_pve(rows, rrd)


def load_pbs():
    auth = {"Authorization": f"PBSAPIToken={I.env('PBS_TOKEN_ID')}:{I.env('PBS_TOKEN_SECRET')}"}
    stores = I.req(I.URL["pbs"] + "/api2/json/status/datastore-usage", auth)["data"]
    groups = []
    for s in stores:
        for g in I.req(I.URL["pbs"] + f"/api2/json/admin/datastore/{urllib.parse.quote(s['store'])}/groups", auth)["data"]:
            groups.append({"id": f"{g.get('backup-type')}/{g.get('backup-id')}", "comment": g.get("comment") or "",
                           "count": g.get("backup-count", 0), "last": g.get("last-backup"), "size": g.get("size"), "store": s["store"]})
    tasks = I.req(I.URL["pbs"] + f"/api2/json/nodes/localhost/tasks?since={int(time.time()) - 7 * 86400}&limit=60", auth)["data"]
    return {
        "stores": [{"name": s["store"], "total": s.get("total", 0), "used": s.get("used", 0), "free": s.get("avail", 0),
                    "full_at": s.get("estimated-full-date")} for s in stores],
        "groups": sorted(groups, key=lambda g: -(g["last"] or 0)),
        "tasks": [{"type": t.get("worker_type"), "id": t.get("worker_id") or "", "start": t.get("starttime"),
                   "end": t.get("endtime"), "status": t.get("status") or "running"} for t in tasks[:12]],
    }


def load_pve():
    return {"cluster": _part(lambda: sources.CACHE.get("infra:pve", 25, load_pve_cluster)),
            "pbs": _part(lambda: sources.CACHE.get("infra:pbs", 120, load_pbs))}


# ---------------------------------------------------------------- TrueNAS (port of the old panel)

def _rows(item):
    return [r for r in item.get("data") or [] if r and r[0]]


def _trim_zero(data):
    """Netdata pads the time before its first sample with zeros; treat those rows as missing."""
    for i, r in enumerate(data):
        if any(v for v in r[1:]):
            return data[i:]
    return []


def bucket(data, seconds, reduce_columns):
    out = {}
    for r in data:
        vals = [v for v in r[1:] if v is not None]
        if len(vals) != len(r) - 1 or not vals:
            continue
        slot = r[0] - r[0] % seconds
        s = out.setdefault(slot, [0.0, 0])
        s[0] += reduce_columns(r[1:])
        s[1] += 1
    return {k: v[0] / v[1] for k, v in out.items()}


def series(slots, values):
    return [None if s not in values else round(values[s], 2) for s in slots]


def _pool_disks(t):
    pool = t.call("pool.query")[0]
    sizes = {d["name"]: d["size"] for d in t.call("disk.query")}
    members = []
    for vdev in pool["topology"]["data"]:
        for c in vdev["children"]:
            st = c.get("stats") or {}
            size = sizes.get(c.get("disk"), 0)
            members.append({"name": c.get("disk"), "label": f"{round(size / 1e12)}T", "size": size, "status": c.get("status"),
                            "errors": sum(st.get(k) or 0 for k in ("read_errors", "write_errors", "checksum_errors"))})
    return pool, members


def nas_live():
    t = I.TrueNAS(I.URL["truenas"], I.env("TRUENAS_API_KEY"))
    try:
        now = int(time.time())
        info = t.call("system.info")
        pool, members = _pool_disks(t)
        sets = t.call("pool.dataset.query", [[["pool", "=", pool["name"]]],
                                             {"extra": {"retrieve_children": False, "properties": ["used", "available", "quota"]}}])
        root = next(d for d in sets if d["name"] == pool["name"])
        children = [{"name": d["name"].split("/", 1)[1], "used": d["used"]["parsed"]}
                    for d in sets if d["name"].count("/") == 1 and not d["name"].split("/")[1].startswith(".")]
        rest = root["used"]["parsed"] - sum(c["used"] for c in children)
        if rest > 0:
            children.append({"name": "其他", "used": rest})
        alerts = [a for a in t.call("alert.list") if not a.get("dismissed")]
        scan = pool.get("scan") or {}
        graphs = [{"name": "cpu"}, {"name": "memory"}, {"name": "arcsize"}]
        ifaces = [i["id"] for i in t.call("interface.query")]
        graphs += [{"name": "interface", "identifier": i} for i in ifaces]
        res = t.call("reporting.netdata_get_data", [graphs, {"start": now - 3600, "end": now - 5, "aggregate": False}])
    finally:
        t.close()
    by = {}
    for item in res:
        by.setdefault(item["name"], []).append(item)
    slots = list(range((now - 3600) - (now - 3600) % 60, now, 60))
    cpu = bucket(_rows(by["cpu"][0]), 60, lambda c: c[0] or 0) if by.get("cpu") else {}
    down, up = {}, {}
    for item in by.get("interface", []):
        legend = item.get("legend") or []
        rx = legend.index("received") if "received" in legend else 1
        tx = legend.index("sent") if "sent" in legend else 2
        for k, v in bucket(_rows(item), 60, lambda c: abs(c[rx - 1] or 0)).items():
            down[k] = down.get(k, 0) + v
        for k, v in bucket(_rows(item), 60, lambda c: abs(c[tx - 1] or 0)).items():
            up[k] = up.get(k, 0) + v

    def last(name):
        items = by.get(name) or []
        return next((r for r in reversed(_rows(items[0])) if all(v is not None for v in r[1:])), [0, 0]) if items else [0, 0]

    end = scan.get("end_time")
    return {
        "now": now, "version": info.get("version"), "uptime": info.get("uptime_seconds"), "model": info.get("model"),
        "pool": {"name": pool["name"], "status": pool["status"], "healthy": pool["healthy"], "used": root["used"]["parsed"],
                 "free": root["available"]["parsed"], "layout": pool["topology"]["data"][0]["type"],
                 "scrub": end.get("$date") if isinstance(end, dict) else None, "scrub_state": scan.get("state"),
                 "scrub_errors": scan.get("errors")},
        "disks": [{k: m[k] for k in ("label", "size", "status", "errors")} for m in members],
        "datasets": sorted(children, key=lambda d: -d["used"]),
        "mem": {"total": info.get("physmem"), "available": last("memory")[1], "arc": last("arcsize")[1]},
        "alerts": [{"level": a.get("level"), "text": (a.get("formatted") or a.get("klass") or "")[:160]} for a in alerts[:6]],
        "live": {"t": slots, "cpu": series(slots, cpu), "down": series(slots, down), "up": series(slots, up)},
    }


def nas_history():
    t = I.TrueNAS(I.URL["truenas"], I.env("TRUENAS_API_KEY"))
    try:
        now = int(time.time())
        pool, members = _pool_disks(t)
        names = {m["name"]: m["label"] for m in members}
        ids = {}
        for g in t.call("reporting.netdata_graphs"):
            if g["name"] == "disk":
                for ident in g.get("identifiers") or []:
                    dev = ident.split(" ", 1)[0]
                    if dev in names:
                        ids[ident] = names[dev]
        ifaces = [i["id"] for i in t.call("interface.query")]
        week = now - 7 * 86400
        graphs = [{"name": "cpu"}] + [{"name": "disk", "identifier": i} for i in ids] + [{"name": "interface", "identifier": i} for i in ifaces]
        res = t.call("reporting.netdata_get_data", [graphs, {"start": week, "end": now - 5, "aggregate": False}])
        day, step = now - 86400, 900
        lane_res = t.call("reporting.netdata_get_data", [[{"name": "disk", "identifier": i} for i in ids],
                                                         {"start": day, "end": now - 5, "aggregate": False}])
    finally:
        t.close()
    hour_slots = list(range(week - week % 3600, now, 3600))
    cpu, disk, net = {}, {}, {}
    for item in res:
        if item["name"] == "cpu":
            cpu = bucket(_trim_zero(_rows(item)), 3600, lambda c: c[0] or 0)
        elif item["name"] == "disk":
            for k, v in bucket(_trim_zero(_rows(item)), 3600, lambda c: sum(abs(x or 0) for x in c)).items():
                disk[k] = disk.get(k, 0) + v
        else:
            for k, v in bucket(_trim_zero(_rows(item)), 3600, lambda c: sum(abs(x or 0) for x in c)).items():
                net[k] = net.get(k, 0) + v
    lane_slots = list(range(day - day % step, now, step))
    lanes = {}
    for item in lane_res:
        label = ids.get(item.get("identifier"))
        if label:
            lanes[label] = series(lane_slots, bucket(_trim_zero(_rows(item)), step, lambda c: sum(abs(x or 0) for x in c)))
    return {"week": {"t": hour_slots, "cpu": series(hour_slots, cpu), "disk": series(hour_slots, disk), "net": series(hour_slots, net)},
            "lanes": {"t": lane_slots, "step": step, "disks": lanes}}


def load_nas():
    live = sources.CACHE.get("infra:nas-live", 25, nas_live)
    hist = sources.CACHE.get("infra:nas-history", 300, nas_history)
    out = {}
    if live.get("ok"):
        out.update({k: v for k, v in live.items() if k not in ("ok", "at", "stale")})
    else:
        out["error"] = "暂时取不到 TrueNAS 数据"
    if hist.get("ok"):
        out.update({k: v for k, v in hist.items() if k not in ("ok", "at", "stale")})
    return out


# ---------------------------------------------------------------- Kubernetes storage

def parse_pvcs(info, req, used, cap, node_of):
    """PVCs that exist now (kube-state-metrics), sized by their request. local-path volumes are plain
    directories, so kubelet reports the node's whole disk for them: their usage is shown only when the
    volume has its own filesystem (capacity close to the request); otherwise the node's free space is
    what limits them (shared=True)."""
    out = []
    for key, sc in info.items():
        total = req.get(key) or 0
        c, u = cap.get(key), used.get(key)
        own = bool(c and total and abs(c - total) / total < 0.2)
        out.append({"ns": key[0], "name": key[1], "class": sc, "node": node_of.get(key), "total": total,
                    "used": u if own else None, "free": (c - u) if own and u is not None else None, "shared": not own})
    return sorted(out, key=lambda p: (-(p["used"] or 0) / max(1, p["total"]), -p["total"], p["ns"], p["name"]))


def load_storage():
    def by_pvc(q, value=True):
        return {(r["metric"].get("namespace"), r["metric"].get("persistentvolumeclaim")):
                (float(r["value"][1]) if value else r["metric"]) for r in sources.prom(q)}
    info = {k: m.get("storageclass") or "" for k, m in by_pvc("kube_persistentvolumeclaim_info", value=False).items()}
    req = by_pvc("max by (namespace, persistentvolumeclaim) (kube_persistentvolumeclaim_resource_requests_storage_bytes)")
    used = by_pvc("max by (namespace, persistentvolumeclaim) (kubelet_volume_stats_used_bytes)")
    cap = by_pvc("max by (namespace, persistentvolumeclaim) (kubelet_volume_stats_capacity_bytes)")
    node_of = {k: m.get("node") for k, m in by_pvc("kubelet_volume_stats_capacity_bytes", value=False).items()}
    k8s = {r["metric"].get("node") for r in sources.prom("kube_node_info")}
    sel = '{mountpoint="/",fstype!~"tmpfs|overlay"} * on (instance) group_left(nodename) node_uname_info'
    size = {r["metric"].get("nodename"): float(r["value"][1]) for r in sources.prom("node_filesystem_size_bytes" + sel)}
    nodes = []
    for r in sources.prom("node_filesystem_avail_bytes" + sel):
        n = r["metric"].get("nodename")
        if n in k8s and size.get(n):
            free = float(r["value"][1])
            nodes.append({"name": n, "total": size[n], "free": free, "used": size[n] - free})
    return {"pvcs": parse_pvcs(info, req, used, cap, node_of), "nodes": sorted(nodes, key=lambda n: n["name"])}


# ---------------------------------------------------------------- disks, DNS and uptime

def parse_scrutiny(summary):
    out = []
    for d in ((summary.get("data") or {}).get("summary") or {}).values():
        dev, smart = d.get("device") or {}, d.get("smart") or {}
        out.append({"name": dev.get("device_name"), "model": dev.get("model_name") or dev.get("device_name"),
                    "host": dev.get("host_id"), "size": dev.get("capacity") or 0, "type": "HDD" if dev.get("rotational_speed") else "SSD",
                    "temp": smart.get("temp"), "hours": smart.get("power_on_hours"), "status": dev.get("device_status", 0)})
    return sorted(out, key=lambda d: (d["status"] == 0, -(d["temp"] or 0)))


def adguard_detail(name):
    s = I.req(I.URL[name] + "/control/stats", I.basic(I.env("ADGUARD_USERNAME"), I.env("ADGUARD_PASSWORD")))
    pair = lambda rows, n: [{"name": k, "count": v} for d in (rows or [])[:n] for k, v in d.items()]
    return {"name": name, "queries": s.get("num_dns_queries", 0), "blocked": s.get("num_blocked_filtering", 0),
            "avg_ms": round((s.get("avg_processing_time") or 0) * 1000, 1), "units": s.get("time_units"),
            "series": s.get("dns_queries") or [], "blocked_series": s.get("blocked_filtering") or [],
            "top_blocked": pair(s.get("top_blocked_domains"), 6), "top_clients": pair(s.get("top_clients"), 6)}


def parse_kuma(text):
    mons = {}
    for line in text.splitlines():
        if not line.startswith(("monitor_status{", "monitor_response_time{", "monitor_cert_days_remaining{")):
            continue
        metric, rest = line.split("{", 1)
        labels, value = rest.rsplit("} ", 1) if "} " in rest else (rest, "0")
        name = labels.split('monitor_name="', 1)[-1].split('"', 1)[0]
        kind = labels.split('monitor_type="', 1)[-1].split('"', 1)[0] if 'monitor_type="' in labels else ""
        m = mons.setdefault(name, {"name": name, "type": kind, "up": None, "ms": None, "cert_days": None})
        try:
            v = float(value.strip())
        except ValueError:
            continue
        if metric == "monitor_status":
            m["up"] = v == 1
        elif metric == "monitor_response_time":
            m["ms"] = round(v)
        else:
            m["cert_days"] = round(v)
    return sorted(mons.values(), key=lambda m: (m["up"] is not False, m["name"]))


def load_health():
    def kuma():
        body, _ = I.req(I.URL["kuma"] + "/metrics", I.basic(I.env("KUMA_USERNAME"), I.env("KUMA_PASSWORD")), raw=True)
        return {"monitors": parse_kuma(body.decode())}
    return {
        "disks": _part(lambda: {"items": parse_scrutiny(I.req(I.URL["scrutiny"] + "/api/summary"))}),
        "dns": [_part(lambda n=n: adguard_detail(n)) for n in ("adguard-a", "adguard-b")],
        "kuma": _part(kuma),
    }
