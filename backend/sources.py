"""Data sources for the dashboard: each loader returns a JSON-able dict, cached by Cache.

Carried over from the ops panel (homelab repo, hosts/ops-panel/server.py): cicd, cluster, radar,
geo (four-city weather), me (home city weather in detail), stars, skills, ai. HTTP, auth and the
push stream live in app.py. Python standard library only.
"""
import datetime
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ARGOCD = os.environ.get("ARGOCD_URL", "http://argocd-server.argocd.svc")
ARGOCD_TOKEN_FILE = os.environ.get("ARGOCD_TOKEN_FILE", "/secret/argocd_token")
PROMETHEUS = os.environ.get("PROMETHEUS_URL", "http://kps-prometheus.monitoring.svc:9090")
STARS = os.environ.get("STARS_URL", "https://stars.dev.example.com/api/top")
REPO = os.environ.get("CI_REPO", "yimin12/star-monitor")
FORGEJO = os.environ.get("FORGEJO_URL", "https://git.dev.example.com")
SKILLS_DIR = os.environ.get("SKILLS_DIR", "/skills")
MAX_SKILL_FILE = 256 * 1024
UA = {"User-Agent": "homelab-dashboard", "Accept": "application/json"}

# Components whose running version is read from kube-state-metrics and compared
# with the latest GitHub release. Pattern: image or label regex -> repo.
COMPONENTS = [
    ("k3s", "kubelet", r"v(\d+\.\d+\.\d+)\+k3s\d+", "k3s-io/k3s"),
    ("Argo CD", "image", r"quay\.io/argoproj/argocd:v([\d.]+)", "argoproj/argo-cd"),
    ("Istio", "image", r"istio/pilot:([\d.]+)", "istio/istio"),
    ("cert-manager", "image", r"cert-manager-controller:v([\d.]+)", "cert-manager/cert-manager"),
    ("Authentik", "image", r"goauthentik/server:([\d.]+)", "goauthentik/authentik"),
    ("Vaultwarden", "image", r"vaultwarden/server:([\d.]+)", "dani-garcia/vaultwarden"),
    ("Vault", "image", r"hashicorp/vault:([\d.]+)", "hashicorp/vault"),
    ("Immich", "image", r"immich-server:v([\d.]+)", "immich-app/immich"),
    ("Paperless", "image", r"paperless-ngx:([\d.]+)", "paperless-ngx/paperless-ngx"),
    ("n8n", "image", r"n8nio/n8n:([\d.]+)", "n8n-io/n8n"),
]
CITIES = [("Reykjavik", 64.15, -21.94), ("Nairobi", -1.29, 36.82), ("Auckland", -36.85, 174.76),
          ("Lima", -12.05, -77.04)]
HOME_CITY = ("Lisbon", 38.72, -9.14)  # Demo city for the home page weather card.


def fetch(url, headers=None, timeout=12):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


class Cache:
    """Per-key cache. A failed refresh keeps serving the last good value, marked stale."""

    def __init__(self):
        self.lock = threading.Lock()
        self.data = {}

    def get(self, key, ttl, load):
        with self.lock:
            hit = self.data.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        try:
            value = {"ok": True, "at": int(time.time()), **load()}
        except Exception as err:
            print(f"{key} error:", type(err).__name__, str(err)[:200], flush=True)
            if hit:
                return {**hit[1], "stale": True}
            return {"ok": False, "error": f"{key} unavailable"}
        with self.lock:
            self.data[key] = (time.time(), value)
        return value

    def forget(self, key):
        """Drops a key, so its next get loads afresh (after a change the TTL would hide)."""
        with self.lock:
            self.data.pop(key, None)


CACHE = Cache()


def argocd_token():
    """From the env var (Secret dashboard/integrations) or, as in the old ops panel, a mounted file."""
    return os.environ.get("ARGOCD_TOKEN") or open(ARGOCD_TOKEN_FILE).read().strip()


# Forgejo lists one entry per job ("task"); a pipeline run is all tasks sharing run_number.
# Map them to the GitHub-style status/conclusion fields the widget already understands.
_DONE = {"success", "failure", "cancelled", "skipped"}


def _job(t):
    st = t.get("status") or ""
    return {"status": "completed" if st in _DONE else "in_progress", "conclusion": st if st in _DONE else None}


def forgejo_runs(tasks):
    by_run = {}
    for t in tasks:
        by_run.setdefault(t.get("run_number"), []).append(t)
    runs, jobs = [], []
    for num, ts in sorted(by_run.items(), key=lambda kv: -(kv[0] or 0)):
        if not any(t.get("name") == "image" for t in ts):  # pushes to main only; PR runs stop after test
            continue
        ts.sort(key=lambda t: t.get("run_started_at") or "")
        sts = [t.get("status") for t in ts]
        if any(x not in _DONE for x in sts):
            status, concl = "in_progress", None
        else:
            status = "completed"
            concl = "failure" if "failure" in sts else "cancelled" if "cancelled" in sts else "success"
        first, last = ts[0], ts[-1]
        runs.append({"id": num, "sha": (first.get("head_sha") or "")[:7], "title": (first.get("display_title") or "")[:90],
                     "status": status, "conclusion": concl, "started": first.get("run_started_at"),
                     "updated": max(t.get("updated_at") or "" for t in ts), "url": first.get("url")})
        if not jobs:
            jobs = [{"name": t.get("name"), **_job(t), "started": t.get("run_started_at"),
                     "completed": t.get("updated_at") if t.get("status") in _DONE else None} for t in ts]
    return runs, jobs


def load_cicd():
    auth = {"Authorization": "Bearer " + argocd_token()}
    apps = []
    for a in fetch(ARGOCD + "/api/v1/applications", auth).get("items") or []:
        st = a.get("status") or {}
        history = [{"revision": (h.get("revision") or "")[:7], "at": h.get("deployedAt"),
                    "started": h.get("deployStartedAt")} for h in (st.get("history") or [])][-10:]
        op = st.get("operationState") or {}
        apps.append({
            "name": a["metadata"]["name"],
            "sync": (st.get("sync") or {}).get("status"),
            "health": (st.get("health") or {}).get("status"),
            "revision": ((st.get("sync") or {}).get("revision") or "")[:7],
            "images": (st.get("summary") or {}).get("images") or [],
            "phase": op.get("phase"),
            "finished": op.get("finishedAt"),
            "history": history[::-1],
        })
    runs, jobs = forgejo_runs(fetch(f"{FORGEJO}/api/v1/repos/{REPO}/actions/tasks?limit=50").get("workflow_runs") or [])
    return {"repo": REPO, "apps": apps, "runs": runs[:6], "jobs": jobs}


def prom(query):
    url = PROMETHEUS + "/api/v1/query?" + urllib.parse.urlencode({"query": query})
    return fetch(url).get("data", {}).get("result") or []


def prom_range(query, hours, step, end=None):
    """Range query over the last `hours` up to `end` (default now). Callers that join several queries by
    sample timestamp must pass one shared `end`, or a second ticking over between calls shifts the samples."""
    end = int(time.time()) if end is None else int(end)
    url = PROMETHEUS + "/api/v1/query_range?" + urllib.parse.urlencode(
        {"query": query, "start": end - hours * 3600, "end": end, "step": step})
    return fetch(url).get("data", {}).get("result") or []


def load_cluster():
    cpu = {r["metric"].get("node"): float(r["value"][1]) for r in prom(
        '1 - avg by (node) (rate(node_cpu_seconds_total{mode="idle"}[5m]) * on (instance) group_left(node) '
        'label_replace(node_uname_info, "node", "$1", "nodename", "(.*)"))')}
    if not cpu:
        cpu = {r["metric"].get("instance"): float(r["value"][1]) for r in prom(
            '1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))')}
    mem = {r["metric"].get("nodename") or r["metric"].get("instance"): float(r["value"][1]) for r in prom(
        '(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * on (instance) group_left(nodename) node_uname_info')}
    # Kubernetes nodes only; the Proxmox widget already shows the two hosts.
    k8s = {r["metric"].get("node") for r in prom("kube_node_info")}
    nodes = sorted(n for n in set(cpu) | set(mem) if n in k8s)
    # 24 h of node CPU, one cell per 30 minutes.
    hist = {}
    for r in prom_range('1 - avg by (nodename) (rate(node_cpu_seconds_total{mode="idle"}[30m]) * on (instance) '
                        'group_left(nodename) node_uname_info)', 24, 1800):
        hist[r["metric"].get("nodename")] = [round(float(v), 3) for _, v in r["values"]]
    pods_cpu = {(r["metric"]["namespace"], r["metric"]["pod"]): float(r["value"][1]) for r in prom(
        'sum by (namespace, pod) (rate(container_cpu_usage_seconds_total{container!=""}[5m]))')}
    pods_mem = {(r["metric"]["namespace"], r["metric"]["pod"]): float(r["value"][1]) for r in prom(
        'sum by (namespace, pod) (container_memory_working_set_bytes{container!=""})')}
    pod_node = {(r["metric"]["namespace"], r["metric"]["pod"]): r["metric"].get("node") for r in prom(
        'kube_pod_info')}
    pods = [{"ns": ns, "pod": pod, "node": pod_node.get((ns, pod)), "cpu": round(pods_cpu.get((ns, pod), 0), 4),
             "mem": int(pods_mem.get((ns, pod), 0))} for (ns, pod) in set(pods_cpu) | set(pods_mem)]
    pods.sort(key=lambda p: -p["mem"])
    return {"nodes": [{"name": n, "cpu": round(cpu.get(n, 0), 3), "mem": round(mem.get(n, 0), 3),
                       "history": hist.get(n, [])} for n in nodes], "pods": pods[:60]}


def version_key(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def load_versions():
    images = {r["metric"].get("image", "") for r in prom("kube_pod_container_info")}
    kubelets = {r["metric"].get("kubelet_version", "") for r in prom("kube_node_info")}
    out = []
    for name, kind, pattern, repo in COMPONENTS:
        found = sorted({m.group(1) for s in (kubelets if kind == "kubelet" else images)
                        for m in [re.search(pattern, s)] if m}, key=version_key)
        if not found:
            continue
        try:
            latest = fetch(f"https://api.github.com/repos/{repo}/releases/latest")
            tag = latest.get("tag_name", "")
        except Exception:
            tag = ""
        m = re.search(r"(\d+\.\d+\.\d+)", tag)
        latest_v = m.group(1) if m else ""
        running = found[-1]
        behind = bool(latest_v) and version_key(running) < version_key(latest_v)
        out.append({"name": name, "running": running, "latest": latest_v, "behind": behind, "repo": repo})
    return {"components": out}


def load_weather():
    lat = ",".join(str(c[1]) for c in CITIES)
    lon = ",".join(str(c[2]) for c in CITIES)
    url = ("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 3,
        "current": "temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m",
        "daily": "temperature_2m_max,temperature_2m_min,weather_code"}))
    data = fetch(url)
    data = data if isinstance(data, list) else [data]
    return {"cities": [{"name": c[0], "tz": d.get("timezone"), "current": d.get("current"), "daily": d.get("daily")}
                       for c, d in zip(CITIES, data)]}


def load_me():
    """Home page card: detailed weather and air quality for HOME_CITY, plus the other cities."""
    name, lat, lon = HOME_CITY
    wx = fetch("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 7, "forecast_hours": 25,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day,precipitation",
        "hourly": "temperature_2m,precipitation_probability,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,uv_index_max,precipitation_probability_max"}))
    try:
        aq = fetch("https://air-quality-api.open-meteo.com/v1/air-quality?" + urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "timezone": "auto", "current": "us_aqi,pm2_5"})).get("current")
    except Exception:  # air quality is a nice-to-have; the card works without it
        aq = None
    others = CACHE.get("weather", 900, load_weather).get("cities") or []
    return {"home": {"name": name, "lat": lat, "lon": lon, "tz": wx.get("timezone"), "current": wx.get("current"),
                     "hourly": wx.get("hourly"), "daily": wx.get("daily")},
            "aqi": aq, "cities": [c for c in others if c.get("name") != name]}


def load_stars():
    gh = fetch(STARS + "?limit=5&source=github")
    gl = fetch(STARS + "?limit=3&source=gitlab")
    return {"github": gh.get("items") or [], "gitlab": gl.get("items") or [], "window": gh.get("window")}


def load_skills():
    with open(os.path.join(SKILLS_DIR, "skills.json"), encoding="utf8") as f:
        return json.load(f)


def skill_file(name, rel):
    """Text of one file of a skill, only if the index lists it and it stays inside the pool."""
    idx = CACHE.get("skills", 60, load_skills)
    skill = next((s for s in idx.get("skills", []) if s.get("name") == name), None)
    if not skill or not skill.get("pool_dir"):
        return None
    rel = rel or "SKILL.md"
    if rel not in skill.get("files", []):
        return None
    root = os.path.realpath(SKILLS_DIR)
    path = os.path.realpath(os.path.join(root, skill["pool_dir"], rel))
    if not path.startswith(root + os.sep) or os.path.getsize(path) > MAX_SKILL_FILE:
        return None
    with open(path, encoding="utf8", errors="replace") as f:
        return {"name": name, "file": rel, "files": skill["files"], "text": f.read()}


def ny_today():
    """Today in America/New_York (US DST rules; the Alpine image has no tz database)."""
    t = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    def sunday(month, n):
        d = datetime.date(t.year, month, 1)
        return d + datetime.timedelta(days=(6 - d.weekday()) % 7 + 7 * (n - 1))
    start = datetime.datetime.combine(sunday(3, 2), datetime.time(7))
    end = datetime.datetime.combine(sunday(11, 1), datetime.time(6))
    return (t + datetime.timedelta(hours=-4 if start <= t < end else -5)).date()


def ny_midnight_epoch(day):
    """Unix time of 00:00 New York time on `day` (EDT or EST, whichever applied just after midnight)."""
    for off in (4, 5):
        utc = datetime.datetime.combine(day, datetime.time(off), tzinfo=datetime.timezone.utc)
        # The offset is right when ny_today() rules give `day` at that instant.
        t = utc.replace(tzinfo=None)
        y = t.year

        def sunday(month, n):
            d = datetime.date(y, month, 1)
            return d + datetime.timedelta(days=(6 - d.weekday()) % 7 + 7 * (n - 1))
        dst = datetime.datetime.combine(sunday(3, 2), datetime.time(7)) <= t < datetime.datetime.combine(sunday(11, 1), datetime.time(6))
        if (off == 4) == dst:
            return int(utc.timestamp())
    return int(datetime.datetime.combine(day, datetime.time(5), tzinfo=datetime.timezone.utc).timestamp())


QUOTA_ORDER = ("claude", "codex", "antigravity")  # the quota card lists these first, in this order; other tools follow by name


def load_ai():
    today = ny_today()
    days = [(today - datetime.timedelta(days=i)).isoformat() for i in range(29, -1, -1)]
    week, month = set(days[-7:]), today.strftime("%Y-%m")
    up = {r["metric"]["node"]: (r["value"][1] == "1") for r in prom("ai_usage_up")}
    if not up:
        raise RuntimeError("no ai_usage metrics in Prometheus")
    seen = {r["metric"]["node"]: int(float(r["value"][1])) for r in prom("ai_usage_last_success_timestamp_seconds")}
    nodes = {n: {"name": n, "up": up.get(n, False), "last_ok": seen.get(n, 0), "today": 0.0, "week": 0.0,
                 "days30": 0.0, "month": 0.0, "total": 0.0, "tokens30": 0} for n in up}
    daily = {d: {} for d in days}
    models = {}
    for r in prom("ai_usage_day_cost_usd"):
        m, usd = r["metric"], float(r["value"][1])
        n, d = m.get("node"), m.get("day", "")
        if n not in nodes:
            continue
        row = nodes[n]
        if d == today.isoformat():
            row["today"] += usd
        if d in week:
            row["week"] += usd
        if d.startswith(month):
            row["month"] += usd
        if d in daily:
            row["days30"] += usd
            daily[d][n] = daily[d].get(n, 0) + usd
            key = m.get("model", "?")
            models.setdefault(key, {"model": key, "tool": m.get("tool"), "usd": 0.0, "tokens": 0})["usd"] += usd
    for r in prom('sum by (node, day, model) (ai_usage_day_tokens)'):
        m, v = r["metric"], int(float(r["value"][1]))
        if m.get("day") in daily and m.get("node") in nodes:
            nodes[m["node"]]["tokens30"] += v
            if m.get("model") in models:
                models[m["model"]]["tokens"] += v
    for r in prom("sum by (node) (ai_usage_cost_usd_total)"):
        if r["metric"].get("node") in nodes:
            nodes[r["metric"]["node"]]["total"] = float(r["value"][1])
    unpriced = sorted({r["metric"].get("model") for r in prom("ai_usage_unpriced_requests_total > 0")})
    # Activity: today and last 7 days, summed over machines.
    act = {"today": {}, "week": {}}
    for r in prom("ai_usage_day_activity"):
        m, v = r["metric"], int(float(r["value"][1]))
        d, kind = m.get("day", ""), m.get("kind", "")
        if d == today.isoformat():
            act["today"][kind] = act["today"].get(kind, 0) + v
        if d in week:
            act["week"][kind] = act["week"].get(kind, 0) + v
    # Projects: last 30 days over all machines.
    projects = {}
    for r in prom("ai_usage_project_day_cost_usd"):
        m = r["metric"]
        if m.get("day") in daily:
            x = projects.setdefault(m.get("project", "?"), {"project": m.get("project", "?"), "usd": 0.0, "nodes": set()})
            x["usd"] += float(r["value"][1])
            x["nodes"].add(m.get("node"))
    top = sorted(projects.values(), key=lambda x: -x["usd"])[:6]
    # Quota: the newest reading per tool (the same account can be read on several machines).
    now = time.time()
    seen_at = {(r["metric"].get("node"), r["metric"].get("tool")): float(r["value"][1])
               for r in prom("ai_usage_limit_observed_timestamp_seconds")}
    limits = {}
    resets = {(r["metric"].get("node"), r["metric"].get("tool"), r["metric"].get("window")): float(r["value"][1])
              for r in prom("ai_usage_limit_resets_timestamp_seconds")}
    for r in prom("ai_usage_limit_used_percent"):
        m = r["metric"]
        node, tool, w = m.get("node"), m.get("tool"), m.get("window")
        at = seen_at.get((node, tool), 0)
        cur = limits.setdefault(tool, {"tool": tool, "at": 0, "node": node, "windows": {}})
        if at > cur["at"]:
            cur.update(at=at, node=node, windows={})
        if at == cur["at"]:
            reset = resets.get((node, tool, w), 0)
            cur["windows"][w] = {"used": 0.0 if reset and reset < now else float(r["value"][1]),
                                 "resets": int(reset), "reset_passed": bool(reset and reset < now)}
    # Orca, per machine.
    orca = {}
    for q, key in (("ai_orca_agents_spawned", "agents"), ("ai_orca_prs_created", "prs"),
                   ("ai_orca_agent_seconds", "seconds"), ("ai_orca_runs", "runs")):
        for r in prom(q):
            orca.setdefault(r["metric"]["node"], {"node": r["metric"]["node"], "tasks": {}})[key] = float(r["value"][1])
    for r in prom("ai_orca_tasks"):
        orca.setdefault(r["metric"]["node"], {"node": r["metric"]["node"], "tasks": {}})["tasks"][r["metric"].get("status")] = int(float(r["value"][1]))
    rnd = lambda x: round(x, 2)
    out = sorted(nodes.values(), key=lambda x: -x["days30"])
    for row in out:
        for k in ("today", "week", "days30", "month", "total"):
            row[k] = rnd(row[k])
    keys = ("today", "week", "days30", "month", "total", "tokens30")
    collected = max((x["last_ok"] for x in out if x["up"]), default=0)
    return {"today": today.isoformat(), "day_start": ny_midnight_epoch(today), "collected": collected, "nodes": out,
            "sum": {k: rnd(sum(x[k] for x in out)) if k != "tokens30" else sum(x[k] for x in out) for k in keys},
            "daily": [{"day": d, "by_node": {n: rnd(v) for n, v in daily[d].items()}} for d in days],
            "models": sorted(({**x, "usd": rnd(x["usd"])} for x in models.values()), key=lambda x: -x["usd"]),
            "unpriced": unpriced, "activity": act,
            "projects": [{"project": x["project"], "usd": rnd(x["usd"]), "nodes": sorted(x["nodes"])} for x in top],
            "limits": [{**v, "at": int(v["at"])} for _, v in sorted(limits.items(), key=lambda kv: (QUOTA_ORDER.index(kv[0]) if kv[0] in QUOTA_ORDER else len(QUOTA_ORDER), kv[0]))],
            "orca": sorted(orca.values(), key=lambda x: -x.get("agents", 0))}


SESSION_ORDER = {"running": 0, "background": 1, "idle": 2}
LIVE_STALE = 300  # a node whose last live poll is older than this shows as "unknown"


def parse_ai_live(up, polled, sessions, now):
    """Live agent state per machine from the ai_live_* metrics (homelab hosts/pve/ai-usage, polled each minute).

    up: [(node, 0|1)], polled: [(node, unix)], sessions: [(labels, last_write)]. A node is "running" when any
    session on it is mid-turn, "background" when a finished turn left a command running (a backtest, a
    download), "idle" when every session waits for a person, "offline" when the poll failed, "unknown" when stale.
    """
    nodes = {n: {"node": n, "up": bool(v), "polled": int(polled_at), "state": "idle", "running": 0, "background": 0, "idle": 0,
                 "last": 0, "sessions": []}
             for (n, v), polled_at in ((x, dict(polled).get(x[0], 0)) for x in up)}
    for labels, last in sessions:
        row = nodes.get(labels.get("node"))
        if row is None:
            continue
        state = labels.get("state") if labels.get("state") in ("running", "background", "idle") else "idle"
        row[state] += 1
        row["last"] = max(row["last"], int(last))
        row["sessions"].append({"tool": labels.get("tool", "?"), "id": labels.get("id", ""),
                                "project": labels.get("project", ""), "title": labels.get("title", ""),
                                "state": state, "last": int(last)})
    for row in nodes.values():
        row["sessions"].sort(key=lambda x: (SESSION_ORDER[x["state"]], -x["last"]))
        if not row["up"]:
            row["state"] = "offline"
        elif now - row["polled"] > LIVE_STALE:
            row["state"] = "unknown"
        elif row["running"]:
            row["state"] = "running"
        elif row["background"]:
            row["state"] = "background"
    order = {"running": 0, "background": 1, "idle": 2, "unknown": 3, "offline": 4}
    out = sorted(nodes.values(), key=lambda r: (order[r["state"]], -r["running"], r["node"]))
    return {"nodes": out, "running": sum(r["running"] for r in out if r["state"] == "running"),
            "background": sum(r["background"] for r in out if r["state"] in ("running", "background")),
            "busy_nodes": sum(1 for r in out if r["state"] == "running")}


def load_ai_live():
    up = [(r["metric"]["node"], int(float(r["value"][1]))) for r in prom("ai_live_up")]
    if not up:
        raise RuntimeError("no ai_live metrics in Prometheus")
    polled = [(r["metric"]["node"], float(r["value"][1])) for r in prom("ai_live_polled_timestamp_seconds")]
    sessions = [(r["metric"], float(r["value"][1])) for r in prom("ai_live_session")]
    return parse_ai_live(up, polled, sessions, time.time())


VIEWS = {
    "cicd": lambda: CACHE.get("cicd", 60, load_cicd),
    "cluster": lambda: CACHE.get("cluster", 30, load_cluster),
    "radar": lambda: CACHE.get("versions", 6 * 3600, load_versions),
    "geo": lambda: CACHE.get("weather", 900, load_weather),
    "me": lambda: CACHE.get("me", 600, load_me),
    "stars": lambda: CACHE.get("stars", 300, load_stars),
    "skills": lambda: CACHE.get("skills", 60, load_skills),
    "ai": lambda: CACHE.get("ai", 60, load_ai),
    "ailive": lambda: CACHE.get("ailive", 10, load_ai_live),
}

