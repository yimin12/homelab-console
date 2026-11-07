"""Tests for sources.forgejo_runs: Forgejo's per-job task list grouped into pipeline runs. No network."""
import unittest

import sources


def task(run, name, status, start, end="", sha="abc1234def"):
    return {"run_number": run, "name": name, "status": status, "head_sha": sha, "display_title": f"commit {run}",
            "run_started_at": start, "updated_at": end or start, "url": f"https://forgejo/runs/{run}"}


class ForgejoRuns(unittest.TestCase):
    def test_groups_jobs_newest_first_and_skips_pr_runs(self):
        tasks = [
            task(3, "deploy", "success", "10:04", "10:05"), task(3, "image", "success", "10:02", "10:03"),
            task(3, "test", "success", "10:00", "10:01"),
            task(2, "test", "success", "09:00", "09:01"),  # PR run: no image job
            task(1, "image", "failure", "08:02", "08:03"), task(1, "test", "success", "08:00", "08:01"),
        ]
        runs, jobs = sources.forgejo_runs(tasks)
        self.assertEqual([r["id"] for r in runs], [3, 1])
        self.assertEqual(runs[0]["conclusion"], "success")
        self.assertEqual(runs[0]["updated"], "10:05")
        self.assertEqual(runs[0]["sha"], "abc1234")
        self.assertEqual(runs[1]["conclusion"], "failure")
        self.assertEqual([j["name"] for j in jobs], ["test", "image", "deploy"])

    def test_running_pipeline_is_in_progress(self):
        runs, jobs = sources.forgejo_runs([task(5, "test", "success", "1", "2"), task(5, "image", "running", "3")])
        self.assertEqual((runs[0]["status"], runs[0]["conclusion"]), ("in_progress", None))
        self.assertEqual((jobs[1]["status"], jobs[1]["conclusion"], jobs[1]["completed"]), ("in_progress", None, None))

    def test_empty(self):
        self.assertEqual(sources.forgejo_runs([]), ([], []))


if __name__ == "__main__":
    unittest.main()
