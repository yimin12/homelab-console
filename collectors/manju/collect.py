#!/usr/bin/env python3
"""AI 漫剧 status collector for the dashboard's /manju page. Runs on orca02 as a systemd user service.

Reads the production tree (~/projects/ai-manju/rea) and writes ~/manju-monitor/status.json every
INTERVAL seconds. The dashboard backend fetches that one file through filehub's SFTP storage
"orca02-home", so nothing listens on orca02 and no new credential exists.

Data only, by the user's decision (2026-11-08): the protagonist has the user's own face, so no image,
audio or video bytes, thumbnails or file contents leave this machine. The file holds names, counts,
sizes, times, scores, the script text from the storyboard spec and log tails with paths shortened.

Read-only towards the production tree: it never writes, moves or opens media files, and it only
lists directories it knows (no deep walk through frame folders).

Stage detection follows round 5's scripts (boards_r5.py, tts_r5.py, timeline_r5.py); later rounds that
keep the same layout (build/<round>/shots_<round>.json, plates/ expr/ emo_ref/ tts/ boards/ ...) work
without changes. Rounds without their own spec in build/<round>/ only appear in the history.
"""
import json, os, re, sys, time, urllib.request

HOME = os.path.expanduser("~")
REA = os.environ.get("MANJU_REA", f"{HOME}/projects/ai-manju/rea")
BUILD = f"{REA}/build"
OUT = os.environ.get("MANJU_OUT", f"{HOME}/manju-monitor/status.json")
CONFIG = os.environ.get("MANJU_CONFIG", f"{HOME}/manju-monitor/config.json")
COMFY = os.environ.get("COMFY", "http://192.168.10.61:8188")
INTERVAL = int(os.environ.get("MANJU_INTERVAL", "15"))
ACTIVE_S = 300          # a stage with a metrics record younger than this counts as running
VIDEO_SKIP = {"_tmp", "tmp", "frames", "emo_ref", "plates", "expr", "boards", "tts", "shot_audio", "chars", "refs"}
SERIES_EXT = (".mp4", ".mkv")


def now():
    return time.time()


def jload(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def ls(d):
    try:
        return sorted(os.listdir(d))
    except OSError:
        return []


def mtime(p):
    try:
        return os.stat(p).st_mtime
    except OSError:
        return 0


def short(text):
    """Log lines carry absolute paths; keep them relative to the production tree."""
    return text.replace(REA + "/", "").replace(HOME, "~")


def tail(p, n=6, width=220):
    try:
        with open(p, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 16384))
            lines = f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []
    return [short(x)[:width] for x in lines]


def parse_t(s):
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- environment


def comfy():
    """The 5090's ComfyUI queue and VRAM (shared with other sessions' jobs)."""
    out = {"ok": False}
    try:
        q = json.load(urllib.request.urlopen(f"{COMFY}/queue", timeout=3))
        out.update(ok=True, running=len(q.get("queue_running") or []), pending=len(q.get("queue_pending") or []))
        s = json.load(urllib.request.urlopen(f"{COMFY}/system_stats", timeout=3))
        dev = (s.get("devices") or [{}])[0]
        gb = 1024 ** 3
        out.update(gpu=(dev.get("name") or "").split(" : ")[0][:60], vram_total_gb=round((dev.get("vram_total") or 0) / gb, 1),
                   vram_free_gb=round((dev.get("vram_free") or 0) / gb, 1), version=(s.get("system") or {}).get("comfyui_version"))
    except Exception as e:  # noqa: BLE001 - the 5090 is often powered off
        out["error"] = type(e).__name__
    return out


SCRIPT_RE = re.compile(r"([\w-]+_r\d+\.py|[\w-]+_v\d+\.py|[\w-]+_e\d+\.py|assemble\w*\.py|sample_cmp\w*\.sh)$")


def procs():
    """Production scripts running now: script name and its sub-command only (never the full command line)."""
    out = []
    for pid in ls("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
            if not any("ai-manju" in a for a in argv) and not any(SCRIPT_RE.search(a) for a in argv):
                continue
            script = next((a for a in argv if SCRIPT_RE.search(os.path.basename(a))), None)
            if not script or argv[0].endswith(("bash", "sh", "timeout")) and not script.endswith(".sh"):
                continue
            i = argv.index(script)
            sub = next((a for a in argv[i + 1:] if not a.startswith("-")), "")
            started = os.stat(f"/proc/{pid}").st_mtime
            out.append({"pid": int(pid), "script": os.path.basename(script), "sub": sub[:24], "started": int(started)})
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda p: p["started"])


def series():
    """Episodes ready for Jellyfin: <series (year)>/Season NN/<series> - SxxEyy - <name>.mp4."""
    out = []
    for name in ls(REA):
        d = f"{REA}/{name}"
        if not re.search(r"\(\d{4}\)$", name) or not os.path.isdir(d):
            continue
        eps = []
        for season in ls(d):
            sd = f"{d}/{season}"
            if not os.path.isdir(sd):
                continue
            files = ls(sd)
            for fn in files:
                if not fn.endswith(SERIES_EXT):
                    continue
                m = re.search(r"S(\d+)E(\d+)\s*-\s*(.+)\.\w+$", fn)
                try:
                    st = os.stat(f"{sd}/{fn}")
                except OSError:  # renamed or removed between the listing and now (publishing)
                    continue
                eps.append({"code": f"S{m.group(1)}E{m.group(2)}" if m else "", "name": m.group(3) if m else fn,
                            "size": st.st_size, "mtime": int(st.st_mtime),
                            "srt": os.path.splitext(fn)[0] + ".srt" in files})
        out.append({"title": re.sub(r"\s*\(\d{4}\)$", "", name), "episodes": sorted(eps, key=lambda e: (e["code"], e["mtime"]))})
    return out


# ---------------------------------------------------------------- rounds


def round_dirs():
    return [x for x in ls(BUILD) if os.path.isdir(f"{BUILD}/{x}") and re.fullmatch(r"(r\d+|v\d+|ohana_e\d+)", x)]


def spec_of(rid):
    """(spec, has_own_dir_spec): build/<rid>/shots_<rid>.json (round 5 on), else build/shots_<rid>.json."""
    own = jload(f"{BUILD}/{rid}/shots_{rid}.json")
    if own:
        return own, True
    alt = {"v2": "shots_ohana_e01_v2", "v3": "shots_ohana_e01_v3", "ohana_e01": "shots_ohana_e01"}.get(rid, f"shots_{rid}")
    return jload(f"{BUILD}/{alt}.json"), False


def shots_of(spec):
    if isinstance(spec, dict):
        s = spec.get("shots")
        return s if isinstance(s, list) else list(s.values()) if isinstance(s, dict) else []
    return spec if isinstance(spec, list) else []


def dir_latest(d):
    """Newest mtime among a round dir and its direct children (cheap: no deep walk)."""
    best = mtime(d)
    for x in ls(d):
        best = max(best, mtime(f"{d}/{x}"))
    return best


def history():
    out = []
    for rid in round_dirs():
        spec, own = spec_of(rid)
        d = f"{BUILD}/{rid}"
        out.append({"id": rid, "title": (spec or {}).get("title", "") if isinstance(spec, dict) else "",
                    "shots": len(shots_of(spec)), "detail": own, "updated": int(dir_latest(d))})
    return sorted(out, key=lambda r: -r["updated"])


def current_round(hist):
    cfg = jload(CONFIG, {}) or {}
    if cfg.get("round") and any(h["id"] == cfg["round"] and h["detail"] for h in hist):
        return cfg["round"]
    detailed = [h for h in hist if h["detail"]]
    return detailed[0]["id"] if detailed else None


def metrics(d):
    recs = []
    for name in ("metrics.jsonl",):
        try:
            with open(f"{d}/{name}", encoding="utf-8") as f:
                for line in f:
                    try:
                        recs.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
    return recs


def job_row(r):
    score = r.get("score")
    return {"t": int(parse_t(r.get("t"))), "kind": r.get("kind") or "", "tag": short(r.get("tag") or r.get("out") or "")[:80],
            "status": r.get("status") or ("success" if r.get("kind") == "tts" else ""),
            "shot": r.get("shot") or r.get("line") or "", "wall_s": r.get("wall_s") or r.get("tts_s"), "exec_s": r.get("exec_s"),
            "vram_min_free_gb": r.get("vram_min_free_gb"), "gate": r.get("gate"), "gate_note": r.get("gate_note"),
            "size_ok": r.get("size_ok"), "frames_ok": r.get("frames_ok"), "model": (r.get("model") or r.get("engine") or "")[:60],
            "seed": r.get("seed"), "cand": r.get("cand"),
            "score": {k: v for k, v in score.items() if isinstance(v, (int, float))} if isinstance(score, dict) else None}


def videos(d, depth=2):
    """mp4 files under the round dir, skipping image/frame folders: {relpath: (size, mtime)}."""
    out = {}

    def walk(p, rel, lvl):
        for x in ls(p):
            full = f"{p}/{x}"
            if os.path.isdir(full):
                if lvl < depth and x not in VIDEO_SKIP and not x.startswith("."):
                    walk(full, f"{rel}{x}/", lvl + 1)
            elif x.endswith(".mp4"):
                st = os.stat(full)
                out[rel + x] = (st.st_size, st.st_mtime)
    walk(d, "", 0)
    return out


def stage(key, label, done, total, files_t, recs, kinds, note="", running_subs=(), procs_=()):
    last = max([files_t] + [x["t"] for x in recs if x["kind"] in kinds], default=0)
    # A script working on this stage wins (a redo such as "emo2" of a finished stage); otherwise a stage
    # with every output is done, and fresh metrics records mean it is still being worked on.
    proc = any(p["sub"].startswith(s) for p in procs_ for s in running_subs if p["sub"])
    running = proc or (kinds and any(x["kind"] in kinds and now() - x["t"] < ACTIVE_S for x in recs))
    if proc:
        state = "running"
    elif total and done >= total:
        state = "done"
    elif running:
        state = "running"
    elif done:
        state = "partial"
    else:
        state = "pending"
    return {"key": key, "label": label, "done": done, "total": total, "state": state, "updated": int(last), "note": note}


def detail(rid, procs_, eps):
    d = f"{BUILD}/{rid}"
    spec, _ = spec_of(rid)
    shots = [s for s in shots_of(spec) if isinstance(s, dict) and s.get("id") and s.get("id") != "END"]
    if not isinstance(spec, dict):
        spec = {}
    lines = [ln for ln in (spec.get("lines") or []) if isinstance(ln, dict) and ln.get("id")]
    expr = spec.get("expr") if isinstance(spec.get("expr"), dict) else {}
    recs = [job_row(r) for r in metrics(d)]
    mine = [p for p in procs_ if p["script"].endswith(f"_{rid}.py")]
    tl = jload(f"{d}/timeline_{rid}.json") or {}
    tl_shots = tl.get("shots") if isinstance(tl.get("shots"), dict) else {}

    plates = [x for x in ls(f"{d}/plates") if x.endswith(".png")]
    scenes = sorted({s.get("scene") for s in shots if s.get("scene")})
    plates_ok = [sc for sc in scenes if any(x == f"{sc}.png" or x.startswith(f"{sc}_") for x in plates)]
    expr_files = [x for x in ls(f"{d}/expr") if re.match(r"^[A-Z]_\w+_s\d+\.png$", x)]
    expr_total = sum(len(v) for v in expr.values() if isinstance(v, dict))
    expr_done = len({x.rsplit("_s", 1)[0] for x in expr_files})
    emos = sorted({ln.get("emo") for ln in lines if ln.get("emo")})
    emo_files = set(ls(f"{d}/emo_ref"))
    emo_done = [e for e in emos if f"{e}.wav" in emo_files]
    tts_files = set(ls(f"{d}/tts"))
    tts_pick = [ln["id"] for ln in lines if f"{ln['id']}.wav" in tts_files]
    tts_cands = sum(1 for x in tts_files if re.match(r".+_c\d+\.wav$", x))
    boards = ls(f"{d}/boards")
    vids = videos(d)
    assemble = {k: v for k, v in vids.items() if k.startswith(("assemble/", "final/")) or "/" not in k and not re.match(r"^P\d+", k)}
    label = round_label(rid)
    published = [e for e in eps if label and label in e["name"]]

    rows = []
    for s in shots:
        sid = s["id"]
        b = [x for x in boards if x.startswith(f"{sid}_") or x.startswith(f"{sid}.")]
        brec = [x for x in recs if x["kind"] == "board" and x["shot"] == sid]
        v = sorted(((k, sz, t) for k, (sz, t) in vids.items() if re.search(rf"(^|/){re.escape(str(sid))}([_.\-]|$)", k)), key=lambda x: -x[2])
        line_ids = [a[0] for a in (s.get("audio") or []) if isinstance(a, (list, tuple)) and a]
        t = tl_shots.get(sid) or {}
        rows.append({
            "id": sid, "size": s.get("size"), "gen": s.get("gen"), "face": bool(s.get("face")), "scene": s.get("scene"),
            "chars": s.get("chars") or [], "speaker": s.get("speaker"), "listener": s.get("listener"), "micro": s.get("micro"),
            "lcut": s.get("lcut"), "gap": s.get("gap"), "board_prompt": s.get("board"), "motion": s.get("motion"),
            "cont": s.get("cont") if isinstance(s.get("cont"), dict) else None, "plan_s": s.get("plan_s"),
            "lines": line_ids, "tl": {"start": t.get("start"), "dur": t.get("dur")} if t else None,
            "plate": s.get("scene") in plates_ok,
            "audio": all(x in tts_pick for x in line_ids) if line_ids else None,
            "shot_audio": f"{sid}.wav" in set(ls(f"{d}/shot_audio")) if s.get("gen") == "ia2v" else None,
            "boards": len(b), "board_gate": next((x["gate"] for x in reversed(brec) if x["gate"] is not None), None),
            "board_score": next((x["score"] for x in reversed(brec) if x["score"]), None),
            "board_tries": len(brec),
            "video": {"file": v[0][0], "size": v[0][1], "mtime": int(v[0][2]), "n": len(v)} if v else None,
        })

    st = [
        stage("spec", "分镜", 1 if shots else 0, 1, mtime(f"{d}/shots_{rid}.json"), recs, (), f"{len(shots)} 镜 · {len(lines)} 句台词"),
        stage("plates", "场景底图", len(plates_ok), len(scenes), mtime(f"{d}/plates"), recs, ("plate",), " · ".join(scenes),
              ("plates",), mine),
        stage("expr", "表情库", expr_done, expr_total, mtime(f"{d}/expr"), recs, ("expr",), "", ("expr",), mine),
        stage("emo", "情绪参考", len(emo_done), len(emos), mtime(f"{d}/emo_ref"), recs, ("emo_ref",), "", ("emo",), mine),
        stage("tts", "配音", len(tts_pick), len(lines), mtime(f"{d}/tts"), recs, ("tts",), f"{tts_cands} 个候选", ("gen", "score"), mine),
        stage("timeline", "时间线", 1 if tl else 0, 1, mtime(f"{d}/timeline_{rid}.json"), recs, (),
              f"{tl.get('total', 0):.1f} s" if tl.get("total") else ""),
        stage("boards", "首帧", sum(1 for r in rows if r["boards"]), len(rows), mtime(f"{d}/boards"), recs, ("board",), "", ("boards",), mine),
        stage("video", "视频生成", sum(1 for r in rows if r["video"]), len(rows), max([r["video"]["mtime"] for r in rows if r["video"]], default=0),
              recs, ("video", "i2v", "ia2v", "ltx", "shot"), ""),
        stage("assemble", "剪辑", 1 if assemble else 0, 1, max([t for _, t in assemble.values()], default=0), recs, ("assemble",),
              next(iter(sorted(assemble, key=lambda k: -assemble[k][1])), "")),
        stage("publish", "发布", 1 if published else 0, 1, max([e["mtime"] for e in published], default=0), recs, (),
              published[-1]["name"] if published else ""),
    ]
    ok = [x for x in recs if x["status"] in ("success", "")]
    gpu = [x for x in recs if x["exec_s"] and x["kind"] != "tts"]
    by_kind = {}
    for x in recs:
        k = by_kind.setdefault(x["kind"] or "?", {"n": 0, "fail": 0, "exec_s": 0.0})
        k["n"] += 1
        k["fail"] += 0 if x["status"] in ("success", "") else 1
        k["exec_s"] = round(k["exec_s"] + (x["exec_s"] or 0), 1)
    logs = [{"name": x, "mtime": int(mtime(f"{d}/{x}")), "tail": tail(f"{d}/{x}")} for x in ls(d) if x.endswith(".log")]
    gates = [x for x in recs if x["gate"] is not None]
    return {
        "id": rid, "title": spec.get("title", ""), "w": spec.get("W"), "h": spec.get("H"), "fps": spec.get("fps"),
        "end_card": spec.get("end_card"), "space": spec.get("space") if isinstance(spec.get("space"), dict) else None,
        "chars": [{"name": k, "outfit": v.get("outfit"), "id_mark": v.get("id_mark"), "expr": sorted((expr.get(k) or {}).keys())}
                  for k, v in (spec.get("chars") or {}).items() if isinstance(v, dict)],
        "lines": [{"id": ln.get("id"), "who": ln.get("who"), "kind": ln.get("kind"), "text": ln.get("text"), "emo": ln.get("emo"),
                   "note": ln.get("note"), "picked": ln.get("id") in tts_pick,
                   "cands": sum(1 for x in tts_files if x.startswith(f"{ln.get('id')}_c"))} for ln in lines],
        "stages": st, "shots": rows,
        "jobs": sorted(recs, key=lambda x: -x["t"])[:60],
        "stats": {"jobs": len(recs), "ok": len(ok), "failed": len(recs) - len(ok), "gpu_s": round(sum(x["exec_s"] for x in gpu), 1),
                  "gate_pass": sum(1 for x in gates if x["gate"]), "gate_total": len(gates),
                  "first": min((x["t"] for x in recs if x["t"]), default=0), "last": max((x["t"] for x in recs), default=0),
                  "by_kind": by_kind},
        "procs": mine, "logs": sorted(logs, key=lambda x: -x["mtime"])[:6],
    }


CN = "零一二三四五六七八九十"


def round_label(rid):
    m = re.fullmatch(r"r(\d+)", rid)
    if not m:
        return ""
    n = int(m.group(1))
    return f"第{CN[n]}轮" if n <= 10 else f"第{n}轮"


# ---------------------------------------------------------------- main


def collect():
    t0 = now()
    pr = procs()
    eps_by_series = series()
    eps = [e for s in eps_by_series for e in s["episodes"]]
    hist = history()
    cur = current_round(hist)
    out = {"v": 1, "ok": True, "generated": int(now()), "host": os.uname().nodename, "comfy": comfy(), "procs": pr,
           "series": eps_by_series, "rounds": hist, "current": detail(cur, pr, eps) if cur else None}
    out["collect_ms"] = int((now() - t0) * 1000)
    return out


def write(data):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.chmod(tmp, 0o600)
    os.replace(tmp, OUT)


def main():
    once = "--once" in sys.argv
    while True:
        try:
            write(collect())
        except Exception as e:  # noqa: BLE001 - keep the loop alive, report the failure on the page
            write({"v": 1, "ok": False, "generated": int(now()), "error": f"{type(e).__name__}: {e}"[:300]})
        if once:
            return
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
