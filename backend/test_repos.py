"""Tests for repos.py (代码 page): commits through 提交 → 检查 → 镜像 → 扫描 → 部署 → 运行. No network."""
import unittest

import repos

T0 = 1_800_000_000  # a fixed "now" for every test


def iso(t):
    import datetime
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat()


def commit(sha, at, msg="change", author="yimin12"):
    return {"sha": sha, "created": iso(at), "html_url": f"https://forgejo/c/{sha}",
            "commit": {"message": msg, "author": {"name": author, "date": iso(at)}, "committer": {"date": iso(at)}}}


def task(run, sha, name, status, start, end=None, event="push", branch="main"):
    return {"run_number": run, "head_sha": sha, "name": name, "status": status, "event": event, "head_branch": branch,
            "display_title": f"run {run}", "url": f"https://forgejo/runs/{run}", "created_at": iso(start),
            "run_started_at": iso(start), "updated_at": iso(end or start)}


def full_run(run, sha, t, status="success"):
    """test → image → scan → deploy, each 60 s, starting at t."""
    return [task(run, sha, "test", "success", t, t + 60), task(run, sha, "image", "success", t + 60, t + 120),
            task(run, sha, "scan", status, t + 120, t + 180),
            *([task(run, sha, "deploy", "success", t + 180, t + 190)] if status == "success" else [])]


CFG = {"id": "demo", "label": "demo", "argo": "demo", "desc": ""}


def app(revision, history=(), health="Healthy"):
    return {"name": "demo", "sync": "Synced", "health": health, "phase": "Succeeded", "revision_full": revision,
            "history_full": [{"revision": r, "deployedAt": iso(t)} for r, t in history], "url": "u"}


def states(c):
    return [s[0] for s in c["stages"]]


class Stages(unittest.TestCase):
    def test_job_names_map_to_stages(self):
        self.assertEqual([repos.stage_of(n) for n in ("test", "lint", "image (web)", "scan (api)", "deploy")],
                         ["check", "check", "image", "scan", "deploy"])

    def test_deployed_commit_is_live_with_argo_time(self):
        t = T0 - 3600
        commits = [commit("d" * 40, t + 200, "Deploy sha-" + "a" * 40, "forgejo-actions[bot]"), commit("a" * 40, t - 30)]
        out = repos.build_repo(CFG, "main", commits, full_run(1, "a" * 40, t), app("d" * 40, [("d" * 40, t + 205)]), T0)
        (c,) = out["commits"]
        self.assertEqual(states(c), ["done"] * 6)
        self.assertEqual(c["stages"][5][2], t + 205)
        self.assertEqual(c["pushed"], t)
        self.assertIsNone(c["current"])

    def test_batch_push_rides_with_newest_commit(self):
        t = T0 - 3600
        commits = [commit("d" * 40, t + 200, "Deploy sha-bbbbbbb", "forgejo-actions[bot]"),
                   commit("b" * 40, t - 10), commit("a" * 40, t - 20)]
        out = repos.build_repo(CFG, "main", commits, full_run(1, "b" * 40, t), app("d" * 40), T0)
        self.assertEqual([states(c) for c in out["commits"]], [["done"] * 6, ["done"] * 6])
        self.assertEqual(out["commits"][1]["run"], 1)

    def test_failed_scan_stops_the_commit(self):
        t = T0 - 3600
        out = repos.build_repo(CFG, "main", [commit("a" * 40, t)], full_run(1, "a" * 40, t, "failure"), app("x"), T0)
        self.assertEqual(states(out["commits"][0]), ["done", "done", "done", "failed", None, None])
        self.assertEqual(repos.chip({**out, "argo": app("x")}, T0), ("扫描失败", "error"))

    def test_waiting_too_long_is_stuck(self):
        t = T0 - 3600
        tasks = [task(1, "a" * 40, "test", "success", t, t + 60), task(1, "a" * 40, "image", "success", t + 60, t + 120),
                 task(1, "a" * 40, "scan", "waiting", t + 120)]
        out = repos.build_repo(CFG, "main", [commit("a" * 40, t)], tasks, app("x"), T0)
        c = out["commits"][0]
        self.assertEqual((c["current"], c["stuck"]), ("scan", "scan"))
        self.assertEqual(repos.chip({**out, "argo": app("x")}, T0), ("卡在扫描", "warn"))

    def test_running_deploy_is_busy_not_stuck(self):
        t = T0 - 100
        tasks = full_run(1, "a" * 40, t)[:3] + [task(1, "a" * 40, "deploy", "running", t + 90)]
        out = repos.build_repo(CFG, "main", [commit("a" * 40, t)], tasks, app("x"), T0)
        self.assertEqual(out["commits"][0]["stuck"], None)
        self.assertEqual(repos.chip({**out, "argo": app("x")}, T0), ("部署中", "busy"))

    def test_commits_before_forgejo_ci_are_unknown_but_live(self):
        t = T0 - 3600
        # a was shipped by the old (GitHub) pipeline's Deploy commit e, before Forgejo's first run.
        commits = [commit("d" * 40, t + 200, "Deploy sha-bbbbbbb", "forgejo-actions[bot]"), commit("b" * 40, t),
                   commit("e" * 40, t - 86000, "Deploy sha-aaaaaaa", "github-actions[bot]"), commit("a" * 40, t - 86400)]
        out = repos.build_repo(CFG, "main", commits, full_run(1, "b" * 40, t), app("d" * 40), T0)
        old = out["commits"][1]
        self.assertTrue(old["legacy"])
        self.assertEqual(states(old), ["done", "unknown", "unknown", "unknown", "unknown", "done"])

    def test_never_deployed_before_forgejo_rides_with_first_run(self):
        t = T0 - 3600
        commits = [commit("d" * 40, t + 200, "Deploy sha-bbbbbbb", "forgejo-actions[bot]"), commit("b" * 40, t),
                   commit("a" * 40, t - 86400)]
        out = repos.build_repo(CFG, "main", commits, full_run(1, "b" * 40, t), app("d" * 40), T0)
        self.assertEqual((out["commits"][1]["legacy"], states(out["commits"][1])), (False, ["done"] * 6))

    def test_cancelled_run_replaced_by_newer_push_counts_as_shipped(self):
        t = T0 - 3600
        commits = [commit("d" * 40, t + 400, "Deploy sha-bbbbbbb", "forgejo-actions[bot]"),
                   commit("b" * 40, t + 100), commit("a" * 40, t)]
        tasks = [task(1, "a" * 40, "test", "cancelled", t, t + 50)] + full_run(2, "b" * 40, t + 100)
        out = repos.build_repo(CFG, "main", commits, tasks, app("d" * 40), T0)
        self.assertEqual(states(out["commits"][1]), ["done", "skipped", "skipped", "skipped", "skipped", "done"])
        self.assertEqual(out["commits"][1]["stages"][5][2], t + 400)  # with b's Deploy commit, not a later one

    def test_failure_fixed_by_a_later_commit_is_recovered(self):
        t = T0 - 3600
        commits = [commit("d" * 40, t + 400, "Deploy sha-bbbbbbb", "forgejo-actions[bot]"),
                   commit("b" * 40, t + 200), commit("a" * 40, t)]
        tasks = full_run(1, "a" * 40, t, "failure") + full_run(2, "b" * 40, t + 200)
        out = repos.build_repo(CFG, "main", commits, tasks, app("d" * 40), T0)
        a = out["commits"][1]
        self.assertTrue(a["recovered"])
        self.assertEqual(states(a)[5], "done")
        self.assertEqual(out["fails_7d"], 1)

    def test_without_argo_running_is_unknown_and_failures_still_show(self):
        t = T0 - 7200
        commits = [commit("d" * 40, t + 200, "Deploy sha-bbbbbbb", "forgejo-actions[bot]"), commit("b" * 40, t)]
        out = repos.build_repo(CFG, "main", commits, full_run(1, "b" * 40, t), None, T0)
        c = out["commits"][0]
        self.assertEqual((states(c)[5], c["stuck"]), ("unknown", None))
        self.assertEqual(repos.chip({**out, "argo": None, "manual": False}, T0), ("运行情况未知", "muted"))
        failed = repos.build_repo(CFG, "main", [commit("a" * 40, t)], full_run(1, "a" * 40, t, "failure"), None, T0)
        self.assertEqual(repos.chip({**failed, "argo": None, "manual": False}, T0), ("扫描失败", "error"))

    def test_pr_runs_are_ignored(self):
        runs = repos.group_runs([task(1, "a" * 40, "test", "success", T0, event="pull_request", branch="feature")], "main")
        self.assertEqual(runs, [])

    def test_repo_without_pipeline_is_manual(self):
        out = repos.build_repo({**CFG, "argo": None}, "main", [commit("a" * 40, T0 - 60)], [], None, T0)
        self.assertEqual(states(out["commits"][0]), ["done"] + ["na"] * 5)
        self.assertEqual(repos.chip({**out, "argo": None, "manual": True}, T0), ("手动 apply", "muted"))


class Work(unittest.TestCase):
    def test_sessions_and_tasks_match_by_folder_title_and_link(self):
        sessions = [
            {"tool": "claude", "project": "homelab-dashboard-code", "title": "x", "state": "running", "node": "mbp", "last": 5},
            {"tool": "codex", "project": "mch-brain", "title": "看板 代码页", "state": "background", "node": "mbp", "last": 4},
            {"tool": "claude", "project": "mch-brain", "title": "AdGuard", "state": "running", "node": "mbp", "last": 3},
            {"tool": "claude", "project": "homelab-dashboard", "title": "idle one", "state": "idle", "node": "mbp", "last": 2},
        ]
        tasks = [{"id": 7, "title": "fix", "state": "progress", "issue_url": "https://git/yimin12/homelab-dashboard/issues/1"},
                 {"id": 8, "title": "done", "state": "ready", "issue_url": "https://git/yimin12/homelab-dashboard/issues/2"}]
        work = repos.match_work("homelab-dashboard", sessions, tasks)
        self.assertEqual([(w["kind"], w["title"]) for w in work], [("claude", "x"), ("codex", "看板 代码页"), ("agent", "fix")])
        self.assertEqual(repos.match_work("mch-brain", sessions, tasks), [])


class Summary(unittest.TestCase):
    def test_counts_moving_stuck_and_last_live(self):
        code = {"repos": [
            {"id": "a", "label": "a", "chip": "卡在扫描", "tone": "warn", "commits": [
                {"title": "x", "sha": "1" * 10, "current": "scan", "stuck": "scan", "pushed": T0 - 60, "legacy": False,
                 "stages": [["done", 0, 0]] * 3 + [["waiting", 0, None], [None, None, None], [None, None, None]]}]},
            {"id": "b", "label": "b", "chip": "运行正常", "tone": "ok", "commits": [
                {"title": "y", "sha": "2" * 10, "current": "image", "stuck": None, "pushed": T0 - 60, "legacy": False,
                 "stages": [["done", 0, 0]] * 2 + [["running", 0, None]] + [[None, None, None]] * 3},
                {"title": "z", "sha": "3" * 10, "current": None, "stuck": None, "pushed": T0 - 600, "legacy": False,
                 "stages": [["done", 0, 0]] * 5 + [["done", T0 - 500, T0 - 500]]}]},
        ]}
        s = repos.summary(code, T0)
        self.assertEqual((s["moving"], s["stuck"], s["failing"], s["last"]["repo"], s["last"]["at"]), (1, 1, 0, "b", T0 - 500))


if __name__ == "__main__":
    unittest.main()
