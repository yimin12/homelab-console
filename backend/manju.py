"""AI 漫剧 page (topic "manju"): the production status of orca02 ~/projects/ai-manju.

collectors/manju/collect.py runs on orca02 (systemd user service manju-monitor) and rewrites
~/manju-monitor/status.json every 15 s. This module reads that file through filehub's SFTP storage
"orca02-home" (same pod network; filehub holds the SSH key), so orca02 exposes no port and the
dashboard holds no new credential. The file is data only: no image, audio or video ever leaves orca02
(the protagonist has the user's own face; user decision 2026-11-08).
"""
import json
import os
import time
import urllib.parse
import urllib.request

FILEHUB = os.environ.get("FILEHUB_URL", "http://filehub.dashboard.svc:8090")
STORAGE = os.environ.get("MANJU_STORAGE", "orca02-home")
PATH = os.environ.get("MANJU_STATUS", "manju-monitor/status.json")
STALE_S = 120  # the collector writes every 15 s; older than this means it stopped (or orca02 is down)
MAX_BYTES = 2 * 1024 * 1024


def fetch_status(opener=urllib.request.urlopen):
    q = urllib.parse.urlencode({"s": STORAGE, "p": PATH})
    req = urllib.request.Request(f"{FILEHUB}/file?{q}", headers={"X-Filehub-User": "dashboard:manju"})
    with opener(req, timeout=10) as r:
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("status.json too large")
    return json.loads(body)


def shape(d, now):
    """Validate the collector's file and add freshness. Raises on a file that is not ours."""
    if not isinstance(d, dict) or d.get("v") != 1:
        raise ValueError("unexpected status.json")
    age = max(0, int(now - (d.get("generated") or 0)))
    if not d.get("ok"):
        return {"collector": {"ok": False, "age": age, "error": str(d.get("error") or "collector error")[:300]}}
    out = {k: d.get(k) for k in ("comfy", "procs", "series", "rounds", "current")}
    out["collector"] = {"ok": age <= STALE_S, "age": age, "host": d.get("host"), "ms": d.get("collect_ms"),
                        "generated": d.get("generated")}
    return out


def load_manju():
    return shape(fetch_status(), time.time())
