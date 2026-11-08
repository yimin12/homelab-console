"""代码 page and home card (topic "contrib"): an ambient contribution graph of the last year.

One cell per day, counting the commits on each deploying repository's default branch (repos.REPOS),
in the home time zone DASH_TZ. CI's own "Deploy sha-…" commits are left out: they are not work.
Also counts commits per hour of the day over the last 30 days, for the page's rhythm strip.

Read only, Forgejo through repos.fj (the dashboard-reader bot). A slow source: the loader is cached
for ten minutes by app.py, and each repository's history is capped at MAX_PAGES pages of 50.
Python standard library only; the counting is pure and tested in test_contrib.py.
"""
import concurrent.futures
import datetime
import time
import zoneinfo
import os

import repos

TZ_NAME = os.environ.get("DASH_TZ", "America/New_York")
WEEKS = 53         # GitHub's graph: 53 columns, Sunday on top
MAX_PAGES = 20     # 1000 commits per repository and year is plenty for this homelab
HOURS_DAYS = 30


def tz():
    try:
        return zoneinfo.ZoneInfo(TZ_NAME)
    except Exception:
        return datetime.timezone.utc


def grid_start(today):
    """The Sunday that starts the first of WEEKS columns ending with the week of `today`."""
    sunday = today - datetime.timedelta(days=(today.weekday() + 1) % 7)
    return sunday - datetime.timedelta(weeks=WEEKS - 1)


def count(commits_by_repo, now, zone):
    """commits_by_repo: {repo_id: [(unix, title)]} → the topic body (without ok/at).

    days: only days with commits, {"d": "YYYY-MM-DD", "n": total, "r": {repo_id: n}}.
    hours: 24 totals of the last HOURS_DAYS days, by local hour."""
    today = datetime.datetime.fromtimestamp(now, zone).date()
    start = grid_start(today)
    days, hours, hours_public = {}, [0] * 24, [0] * 24
    for rid, rows in commits_by_repo.items():
        for at, title in rows:
            if not at or repos.DEPLOY_RE.match(title or ""):
                continue
            local = datetime.datetime.fromtimestamp(at, zone)
            d = local.date()
            if d < start or d > today:
                continue
            row = days.setdefault(d.isoformat(), {"d": d.isoformat(), "n": 0, "r": {}})
            row["n"] += 1
            row["r"][rid] = row["r"].get(rid, 0) + 1
            if at >= now - HOURS_DAYS * 86400:
                hours[local.hour] += 1
                if rid not in repos.FINANCE_REPOS:
                    hours_public[local.hour] += 1
    return {"tz": TZ_NAME, "start": start.isoformat(), "today": today.isoformat(),
            "days": sorted(days.values(), key=lambda x: x["d"]), "hours": hours,
            "hours_public": hours_public}


def fetch_commits(cfg, since):
    rid = cfg["id"]
    branch = repos.fj(f"/repos/{repos.OWNER}/{rid}").get("default_branch") or "main"
    out = []
    for page in range(1, MAX_PAGES + 1):
        batch = repos.fj(f"/repos/{repos.OWNER}/{rid}/commits?sha={branch}&limit=50&page={page}"
                         "&stat=false&verification=false&files=false")
        for c in batch:
            commit = c.get("commit") or {}
            at = repos.ts((commit.get("author") or {}).get("date")) or repos.ts((commit.get("committer") or {}).get("date"))
            out.append((at, (commit.get("message") or "").split("\n", 1)[0]))
        oldest = out[-1][0] if out else None
        if len(batch) < 50 or (oldest and oldest < since):
            break
    return out


def load_contrib():
    now = int(time.time())
    zone = tz()
    since = int(datetime.datetime.combine(grid_start(datetime.datetime.fromtimestamp(now, zone).date()),
                                          datetime.time(), zone).timestamp())
    errors = []

    def one(cfg):
        try:
            return cfg["id"], fetch_commits(cfg, since)
        except Exception as err:
            errors.append(f"{cfg['id']}: {type(err).__name__}")
            return cfg["id"], []

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(repos.REPOS)) as pool:
        got = dict(pool.map(one, repos.REPOS))
    if len(errors) == len(repos.REPOS):
        raise RuntimeError("Forgejo unreachable")
    body = count(got, now, zone)
    return {"ok": True, "at": now, **body, "errors": errors,
            "repos": [{"id": r["id"], "label": r["label"]} for r in repos.REPOS]}


def without_finance(body):
    """The contrib topic without the finance repositories: their counts leave every day, empty days go."""
    if not body.get("ok"):
        return body
    drop = repos.FINANCE_REPOS
    days = []
    for d in body.get("days") or []:
        r = {k: v for k, v in d["r"].items() if k not in drop}
        if r:
            days.append({"d": d["d"], "n": sum(r.values()), "r": r})
    errors = [e for e in body.get("errors") or [] if e.split(":", 1)[0] not in drop]
    return {**body, "days": days, "hours": body.get("hours_public", body.get("hours")), "errors": errors,
            "repos": [x for x in body.get("repos") or [] if x["id"] not in drop]}
