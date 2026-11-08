"""代码 page (topic "code"): the repositories that deploy, what is happening in each, and how far every
recent commit has got: 提交 → 检查 → 镜像 → 扫描 → 部署 → 运行.

Read only. Sources:
  - Forgejo (git.dev.example.com): commits on the default branch, Actions tasks (one per job), open pull
    requests. Token FORGEJO_TOKEN of the restricted bot "dashboard-reader" (read collaborator on these
    repositories; scopes read:repository, read:issue, read:user), Secret dashboard/forgejo-reader.
  - Argo CD: sync, health and deploy history of each repository's app (the ops-panel read-only token
    the CI/CD card already uses).
  - Who is working on a repository right now: live Claude/Codex sessions (topic ailive) and
    homelab-agents tasks (topic agents), matched by the rules in WORK below.

How a commit's stages are worked out (pure functions below, tested in test_repos.py):
  - Pipelines run on pushes to the default branch; a push of several commits runs once, for the newest
    one. So a commit without a run of its own rides with the next newer commit that has one.
  - A run's jobs map to stages by name: image* → 镜像, scan* → 扫描, deploy* → 部署, anything else → 检查.
  - 运行: the deploy job commits "Deploy sha-<commit>"; Argo CD syncs the default branch. A commit runs
    once the newest Deploy commit Argo CD has synced is for it or for a newer commit. Its time comes
    from Argo CD's history (deployedAt of that Deploy commit), else the Deploy commit's own time.
  - Commits from before the repository moved its CI to Forgejo have no runs: their middle stages are
    "unknown" and they count neither for nor against any average.
  - A stage waiting or running longer than STUCK seconds is stuck (卡住).
Python standard library only.
"""
import concurrent.futures
import datetime
import json
import os
import re
import time
import urllib.request

FORGEJO = os.environ.get("FORGEJO_URL", "https://git.dev.example.com")
FORGEJO_TOKEN = os.environ.get("FORGEJO_TOKEN", "")
ARGOCD_UI = os.environ.get("ARGOCD_UI", "https://argocd.dev.example.com")
OWNER = "yimin12"
HISTORY_DAYS = 60  # the page shows up to 30 days and compares with the 30 before
MAX_PAGES = 8      # 50 per page: a cap so a busy repository cannot make a refresh slow
STAGES = ["commit", "check", "image", "scan", "deploy", "live"]
STUCK = {"check": 15 * 60, "image": 20 * 60, "scan": 15 * 60, "deploy": 10 * 60, "live": 10 * 60}

# The repositories with deployments, in page order. argo: the Argo CD app that deploys it (None: applied
# by hand with Terraform/kubectl). desc: one line in Chinese for the page.
REPOS = [
    {"id": "star-monitor", "label": "star-monitor", "argo": "star-monitor",
     "desc": "GitHub / GitLab 新星榜，15 天窗口"},
    {"id": "homelab-dashboard", "label": "homelab-dashboard", "argo": "dashboard",
     "desc": "这个看板：React 前端 + Python API"},
    {"id": "homelab-agents", "label": "homelab-agents", "argo": "agents",
     "desc": "Super-agent：Router、Worker Job、Watchdog"},
    # finance: its commits, pipeline and work describe the user's money, so only admin mode sees it
    # (app.py serves code/codesum/contrib without it and code_admin/codesum_admin/contrib_admin with it).
    {"id": "mch-brain", "label": "Financial Brain", "argo": "quant", "finance": True,
     "desc": "mch-brain，部署在命名空间 quant"},
    {"id": "homelab-k3s", "label": "homelab-k3s", "argo": None,
     "desc": "集群清单、Terraform 和脚本，手动 apply"},
]

# Who works on what. A live session's "project" is the folder it runs in; Orca workspaces all sit under
# mch-brain, so that folder alone says nothing and only the title keywords count for it.
WORK = {
    "star-monitor": {"projects": ("star-monitor",), "words": ("star-monitor", "新星")},
    "homelab-dashboard": {"projects": ("homelab-dashboard",), "words": ("homelab-dashboard", "看板", "dashboard")},
    "homelab-agents": {"projects": ("homelab-agents",), "words": ("homelab-agents", "super-agent", "agent 系统")},
    "mch-brain": {"projects": (), "words": ("financial brain", "mch-brain", "券商", "broker", "e*trade", "etrade",
                                            "robinhood", "wealthfront", "card benefit", "信用卡权益")},
    "homelab-k3s": {"projects": ("homelab", "homelab-tf", "homelab-wt", "homelab-k3s"),
                    "words": ("homelab-k3s", "develop.md", "terraform")},
}
DEPLOY_RE = re.compile(r"^Deploy sha-([0-9a-f]{7,40})\b")


def ts(s):
    """ISO 8601 (Forgejo's offsets or Argo CD's Z) → unix seconds, or None."""
    if not s or s.startswith("0001-"):
        return None
    try:
        return int(datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


# ---------------------------------------------------------------- runs and stages (pure)

def stage_of(job_name):
    n = (job_name or "").lower()
    for prefix in ("image", "scan", "deploy"):
        if n.startswith(prefix):
            return prefix
    return "check"


_JOB = {"success": "done", "skipped": "skipped", "failure": "failed", "cancelled": "cancelled",
        "running": "running", "waiting": "waiting", "blocked": "waiting", "unknown": "waiting"}


def group_runs(tasks, branch):
    """Forgejo tasks → pipeline runs on the default branch (push, dispatch, schedule), newest first."""
    by = {}
    for t in tasks:
        if t.get("event") == "pull_request" or (t.get("head_branch") or branch) != branch:
            continue
        by.setdefault(t.get("run_number"), []).append(t)
    runs = []
    for num, ts_ in by.items():
        jobs = [{"name": t.get("name") or "", "stage": stage_of(t.get("name")), "state": _JOB.get(t.get("status"), "waiting"),
                 "created": ts(t.get("created_at")), "start": ts(t.get("run_started_at")), "end": ts(t.get("updated_at"))}
                for t in ts_]
        states = {j["state"] for j in jobs}
        status = ("failed" if "failed" in states else "cancelled" if "cancelled" in states
                  else "running" if states & {"running", "waiting"} else "done")
        created = min((j["created"] or j["start"] or 0) for j in jobs) or None
        runs.append({"n": num, "sha": ts_[0].get("head_sha") or "", "title": (ts_[0].get("display_title") or "")[:120],
                     "event": ts_[0].get("event"), "url": ts_[0].get("url"), "status": status,
                     "created": created, "end": max((j["end"] or 0) for j in jobs) or None, "jobs": jobs})
    runs.sort(key=lambda r: -(r["n"] or 0))
    return runs


def stage_states(run, now):
    """{stage: (state, start, end)} for check..deploy of one run. state None = not reached."""
    out, blocked = {}, False
    finished = run["status"] != "running"
    prev_end = run["created"]
    for st in STAGES[1:5]:
        jobs = [j for j in run["jobs"] if j["stage"] == st]
        if blocked:
            out[st] = (None, None, None)
            continue
        if not jobs:
            # A finished run without this stage skipped it; an unfinished one has not created it yet.
            out[st] = ("skipped", prev_end, prev_end) if finished else ("waiting", prev_end, None)
            if finished and run["status"] != "done":
                out[st] = (None, None, None)
                blocked = True
            continue
        states = [j["state"] for j in jobs]
        state = ("failed" if "failed" in states else "cancelled" if "cancelled" in states
                 else "running" if "running" in states else "waiting" if "waiting" in states
                 else "skipped" if all(s == "skipped" for s in states) else "done")
        start = min((j["start"] or j["created"] or prev_end or now) for j in jobs)
        end = max((j["end"] or 0) for j in jobs) if state in ("done", "skipped", "failed", "cancelled") else None
        out[st] = (state, start, end)
        if state in ("failed", "cancelled"):
            blocked = True
        prev_end = end or prev_end
    return out


def build_repo(cfg, branch, commits, tasks, app, now):
    """One repository: its recent source commits with per-stage state, and its last runs."""
    runs = group_runs(tasks, branch)
    run_by_sha = {}
    for r in runs:  # newest first, so the first run seen per commit is its latest (re-runs, dispatch)
        run_by_sha.setdefault(r["sha"], r)
    ci_since = min((r["created"] for r in runs if r["created"]), default=None)

    # Commits newest first, as git log gives them. Deploy commits are the pipeline's own bookkeeping.
    rows, deploys = [], []
    for i, c in enumerate(commits):
        msg = ((c.get("commit") or {}).get("message") or "").strip()
        first = msg.splitlines()[0] if msg else ""
        at = ts(((c.get("commit") or {}).get("committer") or {}).get("date")) or ts(c.get("created"))
        m = DEPLOY_RE.match(first)
        if m:
            deploys.append({"i": i, "sha": c["sha"], "src": m.group(1), "at": at})
            continue
        rows.append({"i": i, "sha": c["sha"], "title": first[:120], "at": at,
                     "author": ((c.get("commit") or {}).get("author") or {}).get("name") or "",
                     "url": c.get("html_url")})
    index = {c["sha"]: i for i, c in enumerate(commits)}

    # Which source commit runs now: the newest Deploy commit at or below Argo CD's synced revision.
    live_src_i, live_deploy = None, None
    if app:
        rev_i = index.get(app.get("revision_full") or "")
        for d in deploys:
            # Argo CD's revision not among the branch's recent commits: nothing here is known to run.
            if rev_i is not None and d["i"] >= rev_i:
                src = next((r for r in rows if r["sha"].startswith(d["src"]) or d["src"].startswith(r["sha"][:7])), None)
                if src:
                    live_src_i, live_deploy = src["i"], d
                    break
    history = {h.get("revision"): ts(h.get("deployedAt")) for h in (app or {}).get("history_full", [])}

    # A commit without its own run rides with the nearest newer commit that has one. rows are newest
    # first, so while walking them `newer` holds the run of the closest newer commit that had one.
    newer = None
    for r in rows:
        r["run"] = run_by_sha.get(r["sha"])
        r["carrier"] = r["run"] or newer
        if r["run"]:
            newer = r["run"]

    out = []
    for r in rows:
        # Commits from before the CI moved to Forgejo were built by the old pipeline, not by the first
        # Forgejo run: a Deploy commit older than the first Forgejo run already shipped them (or nothing
        # newer will). Their middle stages are unknown, unless the commit has a run of its own.
        legacy = r["run"] is None and ci_since is not None and (r["at"] or 0) < ci_since and (
            r["carrier"] is None or any(d["i"] < r["i"] and (d["at"] or 0) < ci_since for d in deploys))
        run = None if legacy else r["carrier"]
        stages = {"commit": ("done", r["at"], r["at"])}
        recovered = False
        manual = cfg.get("argo") is None and not runs
        if manual:
            for st in STAGES[1:]:
                stages[st] = ("na", None, None)
        elif legacy or (run is None and ci_since is None):
            for st in STAGES[1:5]:
                stages[st] = ("unknown", None, None)
        elif run is None:
            stages["check"] = ("waiting", r["at"], None)
            for st in STAGES[2:5]:
                stages[st] = (None, None, None)
        else:
            stages.update(stage_states(run, now))
        pushed = (run or {}).get("created") or r["at"]

        if not manual and cfg.get("argo") and not app:
            # Argo CD unreadable (or the app is missing): 运行 is unknown, never stuck.
            stages["live"] = ("unknown", None, None) if stages["deploy"][0] in ("done", "skipped", "unknown") else (None, None, None)
        elif not manual:
            included = live_src_i is not None and r["i"] >= live_src_i
            # A run cancelled because a newer push replaced it, or one that failed and a later commit
            # fixed: the code went out with the newer run. The failure still counts in the repo's runs.
            recovered = included and any(stages[st][0] in ("cancelled", "failed") for st in STAGES[1:5])
            if recovered:
                for st in STAGES[1:5]:
                    if stages[st][0] in ("cancelled", "failed", None):
                        stages[st] = ("skipped", None, None)
            deploy_state = stages["deploy"][0]
            if included and deploy_state in ("done", "skipped", "unknown"):
                d = next((d for d in deploys if run and (d["src"].startswith(run["sha"][:7]) or run["sha"].startswith(d["src"]))), None)
                live_at = history.get(d["sha"]) if d else None
                if live_at is None and d:
                    live_at = d["at"]
                if live_at is None:
                    # No Deploy commit of its own (a cancelled or failed run): it went out with the
                    # nearest newer Deploy commit.
                    nxt = max((x for x in deploys if x["i"] < r["i"]), key=lambda x: x["i"], default=live_deploy)
                    if nxt:
                        live_at = history.get(nxt["sha"]) or nxt["at"]
                health = (app or {}).get("health")
                newest = r["i"] == live_src_i or (run and live_deploy and live_deploy["src"].startswith(run["sha"][:7]))
                if newest and health == "Degraded":
                    stages["live"] = ("failed", live_at, None)
                elif newest and health in ("Progressing", "Missing"):
                    stages["live"] = ("running", live_at, None)
                else:
                    stages["live"] = ("done", live_at, live_at)
            elif deploy_state in ("done", "skipped"):
                start = stages["deploy"][2] or pushed
                stages["live"] = ("running" if app else "waiting", start, None)
            elif deploy_state == "unknown":
                stages["live"] = ("unknown", None, None)
            else:
                stages["live"] = (None, None, None)

        # Stuck: waiting or running past the stage's limit.
        stuck = None
        for st in STAGES[1:]:
            state, start, _ = stages[st]
            if state in ("waiting", "running") and start and now - start > STUCK[st]:
                stuck = st
                break
        cur = next((st for st in STAGES if stages[st][0] not in ("done", "skipped", "na", "unknown")), None)
        out.append({
            "sha": r["sha"][:10], "title": r["title"], "author": r["author"],
            "at": r["at"], "pushed": pushed, "run": (run or {}).get("n"),
            "legacy": legacy, "stuck": stuck, "current": cur, "recovered": bool(not manual and recovered),
            # [state, start, end] per stage, in STAGES order (compact: this topic is the largest one)
            "stages": [list(stages[st]) for st in STAGES],
        })

    last_runs = [{"n": r["n"], "status": r["status"], "title": r["title"], "sha": r["sha"][:7], "at": r["created"],
                  "end": r["end"] if r["status"] != "running" else None, "url": r["url"], "event": r["event"]}
                 for r in runs[:8]]
    fails_7d = sum(1 for r in runs if r["status"] == "failed" and (r["created"] or 0) > now - 7 * 86400)
    return {"commits": out, "runs": last_runs, "ci_since": ci_since, "fails_7d": fails_7d}


def chip(repo, now):
    """Right-hand status chip of a repository row: (text, tone)."""
    commits = repo["commits"]
    argo = repo.get("argo") or {}
    if repo.get("error"):
        return "读取失败", "error"
    if repo.get("manual"):
        last = commits[0]["at"] if commits else None
        return ("手动 apply", "muted") if last else ("没有提交", "muted")
    latest = next((c for c in commits if not c["legacy"]), None)
    names = {"check": "检查", "image": "镜像", "scan": "扫描", "deploy": "部署", "live": "运行"}
    if latest:
        for k, st in enumerate(latest["stages"]):
            if st[0] in ("failed", "cancelled"):
                return f"{names.get(STAGES[k], STAGES[k])}{'失败' if st[0] == 'failed' else '已取消'}", "error"
        if latest["stuck"]:
            return f"卡在{names[latest['stuck']]}", "warn"
        if latest["current"] in ("deploy", "live"):
            return "部署中", "busy"
        if latest["current"]:
            return f"{names[latest['current']]}中", "busy"
    if not argo:
        return "运行情况未知", "muted"
    if argo.get("health") == "Degraded":
        return "运行异常", "error"
    if argo.get("sync") == "OutOfSync" or argo.get("health") in ("Progressing", "Missing"):
        return "部署中", "busy"
    return "运行正常", "ok"


def match_work(repo_id, sessions, tasks):
    """Live Claude/Codex sessions and active agent tasks that touch a repository."""
    rule = WORK.get(repo_id, {"projects": (), "words": ()})
    out = []
    for s in sessions:
        if s.get("state") not in ("running", "background"):
            continue
        proj = (s.get("project") or "").lower()
        title = (s.get("title") or "").lower()
        by_proj = any(proj == p or proj.startswith(p + "-") for p in rule["projects"])
        if by_proj or any(w in title for w in rule["words"]):
            out.append({"kind": s.get("tool") or "claude", "title": s.get("title") or s.get("project") or "",
                        "node": s.get("node"), "state": s.get("state"), "last": s.get("last")})
    for t in tasks:
        if t.get("state") not in ("progress", "waiting", "blocked"):
            continue
        links = " ".join(x or "" for x in (t.get("issue_url"), t.get("pr_url")))
        if f"/{OWNER}/{repo_id}/" in links or repo_id in (t.get("title") or ""):
            out.append({"kind": "agent", "title": t.get("title") or "", "state": t.get("state"),
                        "id": t.get("id"), "last": int(t.get("updated") or 0)})
    out.sort(key=lambda w: (w["state"] != "running", -(w.get("last") or 0)))
    return out


# ---------------------------------------------------------------- fetching

def fj(path):
    h = {"Accept": "application/json", "User-Agent": "homelab-dashboard"}
    if FORGEJO_TOKEN:
        h["Authorization"] = "token " + FORGEJO_TOKEN
    with urllib.request.urlopen(urllib.request.Request(f"{FORGEJO}/api/v1{path}", headers=h), timeout=15) as r:
        return json.load(r)


def fetch_repo(cfg, since):
    rid = cfg["id"]
    meta = fj(f"/repos/{OWNER}/{rid}")
    branch = meta.get("default_branch") or "main"
    commits = []
    for page in range(1, MAX_PAGES + 1):
        batch = fj(f"/repos/{OWNER}/{rid}/commits?sha={branch}&limit=50&page={page}&stat=false&verification=false&files=false")
        commits += batch
        oldest = ts(((batch[-1].get("commit") or {}).get("committer") or {}).get("date")) if batch else None
        if len(batch) < 50 or (oldest and oldest < since):
            break
    commits = [c for c in commits if (ts(((c.get("commit") or {}).get("committer") or {}).get("date")) or 0) >= since]
    tasks = []
    for page in range(1, MAX_PAGES + 1):
        batch = fj(f"/repos/{OWNER}/{rid}/actions/tasks?limit=50&page={page}").get("workflow_runs") or []
        tasks += batch
        oldest = min((ts(t.get("created_at")) or 0 for t in batch), default=0)
        if len(batch) < 50 or oldest < since:
            break
    pulls = fj(f"/repos/{OWNER}/{rid}/pulls?state=open&limit=50")
    return meta, branch, commits, tasks, pulls


def argo_apps(sources):
    """Argo CD apps by name, with the full revisions the commit matching needs."""
    auth = {"Authorization": "Bearer " + sources.argocd_token()}
    apps = {}
    for a in sources.fetch(sources.ARGOCD + "/api/v1/applications", auth).get("items") or []:
        st = a.get("status") or {}
        op = st.get("operationState") or {}
        apps[a["metadata"]["name"]] = {
            "name": a["metadata"]["name"], "sync": (st.get("sync") or {}).get("status"),
            "health": (st.get("health") or {}).get("status"), "phase": op.get("phase"),
            "revision_full": (st.get("sync") or {}).get("revision") or "",
            "history_full": [{"revision": h.get("revision"), "deployedAt": h.get("deployedAt")} for h in st.get("history") or []],
            "url": f"{ARGOCD_UI}/applications/argocd/{a['metadata']['name']}",
        }
    return apps


def load_code(sources, agents_loader):
    now = int(time.time())
    since = now - HISTORY_DAYS * 86400
    try:
        apps, argo_err = argo_apps(sources), None
    except Exception as err:  # the page still shows Forgejo data without Argo CD
        apps, argo_err = {}, f"Argo CD: {type(err).__name__}"
    try:
        live = sources.VIEWS["ailive"]()
        sessions = [{**s, "node": n["node"]} for n in live.get("nodes") or [] for s in n.get("sessions") or []]
    except Exception:
        sessions = []
    try:
        agent_tasks = agents_loader().get("tasks") or []
    except Exception:
        agent_tasks = []

    def one(cfg):
        app = apps.get(cfg["argo"]) if cfg["argo"] else None
        base = {"id": cfg["id"], "label": cfg["label"], "desc": cfg["desc"], "manual": cfg["argo"] is None,
                "url": f"{FORGEJO}/{OWNER}/{cfg['id']}"}
        try:
            meta, branch, commits, tasks, pulls = fetch_repo(cfg, since)
        except Exception as err:
            return {**base, "error": f"Forgejo: {type(err).__name__}", "commits": [], "runs": [], "prs": {"open": 0, "items": []},
                    "argo": None, "work": match_work(cfg["id"], sessions, agent_tasks)}
        built = build_repo(cfg, branch, commits, tasks, app, now)
        if cfg["argo"] is None:  # no pipeline, so no comparison with the period before: 30 days are enough
            built["commits"] = [c for c in built["commits"] if (c["at"] or 0) >= now - 30 * 86400]
        prs = sorted(({"n": p["number"], "title": (p.get("title") or "")[:120], "at": ts(p.get("created_at")),
                       "author": (p.get("user") or {}).get("login"), "url": p.get("html_url"), "draft": bool(p.get("draft"))}
                      for p in pulls), key=lambda p: p["at"] or 0)
        repo = {**base, "branch": branch, **built,
                "prs": {"open": len(prs), "oldest": prs[0]["at"] if prs else None, "items": prs[:5]},
                "argo": None if not app else {k: app[k] for k in ("name", "sync", "health", "phase", "url")},
                "work": match_work(cfg["id"], sessions, agent_tasks)}
        if cfg["argo"] and not app:
            repo["argo_error"] = argo_err or f"Argo CD 里没有应用 {cfg['argo']}"
        repo["chip"], repo["tone"] = chip(repo, now)
        return repo

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(REPOS)) as pool:
        repos = list(pool.map(one, REPOS))
    if all(r.get("error") for r in repos):
        raise RuntimeError(repos[0]["error"])
    return {"now": now, "repos": repos, "argo_error": argo_err}


def summary(code, now=None):
    """Home page card (topic codesum): how many commits are on their way, how many repositories are
    stuck or failing, and the last time something went live."""
    now = now or int(time.time())
    moving, last = 0, None
    for r in code.get("repos") or []:
        for c in r.get("commits") or []:
            if r.get("manual") or c.get("legacy"):
                continue
            states = [s[0] for s in c["stages"]]
            if c.get("current") and not c.get("stuck") and "failed" not in states and (c.get("pushed") or 0) > now - 86400:
                moving += 1
            live = c["stages"][-1]
            if live[0] == "done" and live[2] and (last is None or live[2] > last["at"]):
                last = {"at": live[2], "repo": r["label"], "title": c["title"], "sha": c["sha"][:7]}
    repos = [{"id": r["id"], "label": r["label"], "chip": r.get("chip"), "tone": r.get("tone")} for r in code.get("repos") or []]
    stuck = sum(1 for r in repos if r["tone"] == "warn")
    failing = sum(1 for r in repos if r["tone"] == "error")
    return {"moving": moving, "stuck": stuck, "failing": failing, "last": last, "repos": repos}


FINANCE_REPOS = {r["id"] for r in REPOS if r.get("finance")}


def without_finance(code):
    """The code topic as everyone sees it: the finance repositories left out (admin mode shows them)."""
    if not code.get("repos"):
        return code
    return {**code, "repos": [r for r in code["repos"] if r.get("id") not in FINANCE_REPOS]}
