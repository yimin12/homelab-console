"""filehub phase 4: filename search across every storage and space analysis (homelab develop.md 23.1).

One SQLite file (on the filehub-state PVC, next to the job/audit DB) holds, per storage:
  entries      every file and folder (path, name, size, mtime, is_dir), with an FTS5 index on the
               name and the path for search
  dirs         per folder: total bytes and file count of everything below it, for space analysis
  runs         when each storage was last indexed, how long it took, how many entries, any error

build() walks one storage through a `walk` callable (filehub passes os.walk for NFS and rclone's
recursive list for SFTP) and replaces that storage's rows in one transaction, so a search never sees
half an index. The walk never yields symlinks; the caller's `blocked` check drops credential paths, and
SKIP_DIRS keeps out trees that are huge and never what you are looking for (dependency and cache
folders, the trash). Between nightly runs, filehub's own writes keep the index current through
add() / remove() / move().
"""
import os
import posixpath
import re
import sqlite3
import threading
import time

SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".cache", ".npm", ".pnpm-store", ".gradle",
             ".m2", ".cargo", ".rustup", "target", ".next", ".tox", ".mypy_cache", ".pytest_cache", ".trash",
             "site-packages", ".Trash", "$RECYCLE.BIN", "System Volume Information", ".Spotlight-V100", ".fseventsd"}
MAX_ENTRIES = 3_000_000  # per storage; a walk that grows past this stops and is marked partial

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (storage TEXT, path TEXT, name TEXT, parent TEXT, is_dir INTEGER,
                                    size INTEGER, mtime INTEGER, PRIMARY KEY (storage, path)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS entries_size ON entries (storage, is_dir, size DESC);
CREATE INDEX IF NOT EXISTS entries_parent ON entries (storage, parent, is_dir, size DESC);
CREATE VIRTUAL TABLE IF NOT EXISTS names USING fts5(storage UNINDEXED, path UNINDEXED, name, tokenize = 'trigram');
CREATE TABLE IF NOT EXISTS dirs (storage TEXT, path TEXT, parent TEXT, bytes INTEGER, files INTEGER,
                                 PRIMARY KEY (storage, path)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS dirs_parent ON dirs (storage, parent);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS runs (storage TEXT PRIMARY KEY, started INTEGER, finished INTEGER, entries INTEGER,
                                 bytes INTEGER, partial INTEGER, error TEXT);
"""


def skip(name):
    return name in SKIP_DIRS


class Index:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()

    def close(self):
        self.db.close()

    # ------------------------------------------------------------ building

    def build(self, storage, walk, blocked):
        """Re-index one storage. walk() yields (rel_path, is_dir, size, mtime) for every entry below the
        root (no symlinks) and should not descend into folders for which skip(name) is true. blocked(rel, is_dir)
        drops credential paths. Rows go to a staging table in batches (memory stays flat however big the
        storage is); the swap into the live tables is one transaction, so searches never see half an index.
        Only the per-folder totals are kept in memory (one entry per folder)."""
        started = int(time.time())
        dirs, partial, count, batch = {"": [0, 0]}, False, 0, []
        stage = f"stage_{re.sub(r'[^A-Za-z0-9]', '_', storage)}"
        with self.lock:
            self.db.execute(f"DROP TABLE IF EXISTS temp.{stage}")
            self.db.execute(f"CREATE TEMP TABLE {stage} (path TEXT, name TEXT, parent TEXT, is_dir INTEGER, size INTEGER, mtime INTEGER)")

        def flush():
            with self.lock:
                self.db.executemany(f"INSERT INTO temp.{stage} VALUES (?,?,?,?,?,?)", batch)
            batch.clear()

        try:
            for rel, is_dir, size, mtime in walk():
                parts = rel.split("/")
                if any(skip(p) for p in parts) or blocked(rel, bool(is_dir)):
                    continue
                batch.append((rel, parts[-1], posixpath.dirname(rel), int(is_dir), int(size or 0), int(mtime or 0)))
                if is_dir:
                    dirs.setdefault(rel, [0, 0])
                else:
                    for i in range(len(parts)):  # the size counts for every ancestor folder and the root
                        d = dirs.setdefault("/".join(parts[:i]), [0, 0])
                        d[0] += int(size or 0)
                        d[1] += 1
                count += 1
                if len(batch) >= 5000:
                    flush()
                if count >= MAX_ENTRIES:
                    partial = True
                    break
            flush()
        except Exception as e:  # an unreachable host: keep the previous index, record the error
            with self.lock:
                self.db.execute(f"DROP TABLE IF EXISTS temp.{stage}")
                self.db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?) ON CONFLICT(storage) DO UPDATE SET "
                                "started=excluded.started, finished=excluded.finished, error=excluded.error",
                                (storage, started, int(time.time()), None, None, 0, str(e)[:300]))
                self.db.commit()
            return False
        with self.lock:
            self.db.commit()  # the staged batches; the swap below is one implicit transaction up to commit()
            cur = self.db.cursor()
            for table in ("entries", "names", "dirs"):
                cur.execute(f"DELETE FROM {table} WHERE storage=?", (storage,))
            cur.execute(f"INSERT OR REPLACE INTO entries SELECT ?, path, name, parent, is_dir, size, mtime FROM temp.{stage}", (storage,))
            cur.execute(f"INSERT INTO names (storage, path, name) SELECT ?, path, name FROM temp.{stage}", (storage,))
            cur.executemany("INSERT INTO dirs VALUES (?,?,?,?,?)",
                            [(storage, p, posixpath.dirname(p) if p else None, b, n) for p, (b, n) in dirs.items()])
            cur.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?) ON CONFLICT(storage) DO UPDATE SET started=excluded.started, "
                        "finished=excluded.finished, entries=excluded.entries, bytes=excluded.bytes, partial=excluded.partial, error=NULL",
                        (storage, started, int(time.time()), count, dirs[""][0], int(partial), None))
            self.db.commit()
            self.db.execute(f"DROP TABLE IF EXISTS temp.{stage}")
        return True

    # ------------------------------------------------------------ keeping it current between runs

    def add(self, storage, rel, is_dir, size=0, mtime=None):
        parts = rel.split("/")
        if any(skip(p) for p in parts):
            return
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO entries VALUES (?,?,?,?,?,?,?)",
                            (storage, rel, parts[-1], posixpath.dirname(rel), int(is_dir), int(size or 0), int(mtime or time.time())))
            self.db.execute("DELETE FROM names WHERE storage=? AND path=?", (storage, rel))
            self.db.execute("INSERT INTO names (storage, path, name) VALUES (?,?,?)", (storage, rel, parts[-1]))
            if is_dir:
                self.db.execute("INSERT OR IGNORE INTO dirs VALUES (?,?,?,0,0)", (storage, rel, posixpath.dirname(rel)))
            if not is_dir:  # 0-byte files count as files too, as in a full build
                for i in range(len(parts)):
                    self.db.execute("UPDATE dirs SET bytes = bytes + ?, files = files + 1 WHERE storage=? AND path=?",
                                    (int(size), storage, "/".join(parts[:i])))
            self.db.commit()

    def remove(self, storage, rel):
        """Drop rel and everything below it; folder totals above it shrink by what it held."""
        with self.lock:
            row = self.db.execute("SELECT is_dir, size FROM entries WHERE storage=? AND path=?", (storage, rel)).fetchone()
            if row is None:
                return
            if row[0]:
                held = self.db.execute("SELECT bytes, files FROM dirs WHERE storage=? AND path=?", (storage, rel)).fetchone() or (0, 0)
            else:
                held = (row[1], 1)
            # rel and everything below it: "rel/" <= path < "rel0" ("0" follows "/") uses the primary key.
            lo, hi = rel + "/", rel + "0"
            for table in ("entries", "dirs"):
                self.db.execute(f"DELETE FROM {table} WHERE storage=? AND (path=? OR (path >= ? AND path < ?))", (storage, rel, lo, hi))
            self.db.execute("DELETE FROM names WHERE rowid IN (SELECT rowid FROM names WHERE storage=? AND (path=? OR (path >= ? AND path < ?)))",
                            (storage, rel, lo, hi))
            parts = rel.split("/")
            for i in range(len(parts)):
                self.db.execute("UPDATE dirs SET bytes = max(0, bytes - ?), files = max(0, files - ?) WHERE storage=? AND path=?",
                                (held[0], held[1], storage, "/".join(parts[:i])))
            self.db.commit()

    def refresh(self, storage, rel, kind, walk_below, blocked):
        """Re-index rel (a file or folder that was just written) and, for a folder, everything below it:
        kind is "dir", ("file", (size, mtime)), or None when it no longer exists. Best effort between
        nightly builds: a walk that fails midway leaves that subtree out until the next build, and a
        write that lands while a build is walking is fixed by the following night's build."""
        self.remove(storage, rel)
        if kind is None or blocked(rel, kind == "dir") or any(skip(p) for p in rel.split("/")):
            return
        if kind != "dir":
            size, mtime = kind[1] if isinstance(kind, tuple) else (0, None)
            self.add(storage, rel, False, size, mtime)
            return
        # A folder: all its entries in one transaction, the size totals summed in memory first.
        rows, dirs, total = [(rel, True, 0, None)], {rel: [0, 0]}, [0, 0]
        for sub, is_dir, size, mtime in walk_below():
            path = f"{rel}/{sub}"
            if blocked(path, bool(is_dir)) or any(skip(p) for p in sub.split("/")):
                continue
            rows.append((path, is_dir, size, mtime))
            if is_dir:
                dirs.setdefault(path, [0, 0])
            else:
                parts = sub.split("/")
                for i in range(len(parts)):
                    d = dirs.setdefault("/".join([rel] + parts[:i]), [0, 0])
                    d[0] += int(size or 0)
                    d[1] += 1
                total[0] += int(size or 0)
                total[1] += 1
        now = int(time.time())
        with self.lock:
            cur = self.db.cursor()
            cur.executemany("INSERT OR REPLACE INTO entries VALUES (?,?,?,?,?,?,?)",
                            [(storage, p, posixpath.basename(p), posixpath.dirname(p), int(d), int(z or 0), int(m or now)) for p, d, z, m in rows])
            cur.executemany("INSERT INTO names (storage, path, name) VALUES (?,?,?)", [(storage, p, posixpath.basename(p)) for p, *_ in rows])
            cur.executemany("INSERT OR REPLACE INTO dirs VALUES (?,?,?,?,?)",
                            [(storage, p, posixpath.dirname(p), b, n) for p, (b, n) in dirs.items()])
            parts = rel.split("/")
            for i in range(len(parts)):  # the folders above rel grow by what it holds
                cur.execute("UPDATE dirs SET bytes = bytes + ?, files = files + ? WHERE storage=? AND path=?",
                            (total[0], total[1], storage, "/".join(parts[:i])))
            self.db.commit()

    # ------------------------------------------------------------ queries

    def search(self, q, storages=None, limit=200):
        """Filename search: every word must appear in the name (substring, any case; trigram FTS for words of
        3+ characters, LIKE for shorter ones). Folders first, then by name length (closest match)."""
        words = [w for w in re.split(r"\s+", (q or "").strip()) if w][:6]
        if not words:
            return []
        fts = [w for w in words if len(w) >= 3]
        sql = ("SELECT e.storage, e.path, e.is_dir, e.size, e.mtime FROM names n JOIN entries e "
               "ON e.storage = n.storage AND e.path = n.path WHERE ")
        conds, args = [], []
        if fts:
            conds.append("n.name MATCH ?")
            args.append(" AND ".join('"' + w.replace('"', '""') + '"' for w in fts))
        for w in words:
            if len(w) < 3:
                conds.append("n.name LIKE ? ESCAPE '\\'")
                args.append("%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if storages:
            conds.append("n.storage IN (%s)" % ",".join("?" * len(storages)))
            args += list(storages)
        sql += " AND ".join(conds) + " ORDER BY e.is_dir DESC, length(e.name), e.path LIMIT ?"
        args.append(int(limit))
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        return [{"storage": s, "path": p, "dir": bool(d), "size": z, "mtime": m} for s, p, d, z, m in rows]

    def space(self, storage, rel="", top=40):
        """The folder's children by size (folders with their totals, files with their own size), plus the
        largest files anywhere below it."""
        with self.lock:
            total = self.db.execute("SELECT bytes, files FROM dirs WHERE storage=? AND path=?", (storage, rel)).fetchone()
            kids = self.db.execute("SELECT path, bytes, files FROM dirs WHERE storage=? AND parent=? AND path != '' "
                                   "ORDER BY bytes DESC LIMIT ?", (storage, rel, top)).fetchall()
            files = self.db.execute("SELECT path, size FROM entries WHERE storage=? AND parent=? AND is_dir=0 "
                                    "ORDER BY size DESC LIMIT ?", (storage, rel, top)).fetchall()
            if rel:
                like = rel.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
                biggest = self.db.execute("SELECT path, size, mtime FROM entries WHERE storage=? AND is_dir=0 AND path LIKE ? "
                                          "ESCAPE '\\' ORDER BY size DESC LIMIT 20", (storage, like)).fetchall()
            else:  # the whole storage: straight off the (storage, is_dir, size) index
                biggest = self.db.execute("SELECT path, size, mtime FROM entries WHERE storage=? AND is_dir=0 "
                                          "ORDER BY size DESC LIMIT 20", (storage,)).fetchall()
            run = self.db.execute("SELECT finished, entries, partial, error FROM runs WHERE storage=?", (storage,)).fetchone()
        items = [{"name": posixpath.basename(p), "path": p, "dir": True, "bytes": b, "files": n} for p, b, n in kids]
        items += [{"name": posixpath.basename(p), "path": p, "dir": False, "bytes": z, "files": 1} for p, z in files]
        items.sort(key=lambda x: -x["bytes"])
        return {"storage": storage, "path": rel, "bytes": total[0] if total else None, "files": total[1] if total else None,
                "items": items[:top], "largest": [{"path": p, "bytes": z, "mtime": m} for p, z, m in biggest],
                "indexed": run[0] if run else None, "partial": bool(run and run[2]), "error": run[3] if run else None}

    def meta(self, key, value=None):
        """Read (value None) or write one setting, e.g. the blocklist fingerprint the index was built with."""
        with self.lock:
            if value is None:
                row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
                return row[0] if row else None
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))
            self.db.commit()
            return value

    def status(self):
        with self.lock:
            rows = self.db.execute("SELECT storage, started, finished, entries, bytes, partial, error FROM runs").fetchall()
        return [{"storage": s, "started": a, "finished": f, "entries": n, "bytes": b, "partial": bool(p), "error": e}
                for s, a, f, n, b, p, e in rows]


# ---------------------------------------------------------------- walkers

def walk_local(root, prune=None):
    """os.walk below root without following or listing symlinks; prunes SKIP_DIRS and, when given,
    folders for which prune(rel) is true (credential paths: never descended into)."""
    def gen():
        for d, dirnames, filenames in os.walk(root, followlinks=False):
            rel_d = os.path.relpath(d, root).replace(os.sep, "/")
            rel_d = "" if rel_d == "." else rel_d
            keep = []
            for n in dirnames:
                p = os.path.join(d, n)
                if os.path.islink(p) or skip(n) or (prune and prune(f"{rel_d}/{n}" if rel_d else n)):
                    continue
                keep.append(n)
                try:
                    st = os.lstat(p)
                    yield (f"{rel_d}/{n}" if rel_d else n), True, 0, st.st_mtime
                except OSError:
                    pass
            dirnames[:] = keep
            for n in filenames:
                p = os.path.join(d, n)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if os.path.islink(p):
                    continue
                yield (f"{rel_d}/{n}" if rel_d else n), False, st.st_size, st.st_mtime
    return gen


def walk_rclone(rc, fs, parse_time, prune=None):
    """One rclone operations/list per folder, breadth first (a recursive list would come back as one JSON
    document of the whole tree, in rclone's memory and ours). rclone's listings leave symlinks out
    (skip_links); SKIP_DIRS are not entered. rc is filehub's rc() function."""
    def gen():
        queue = [""]
        while queue:
            d = queue.pop(0)
            try:
                got = rc("operations/list", {"fs": fs, "remote": d, "opt": {"noMimeType": True}}, timeout=120)
            except IOError:
                if not d:
                    raise  # the root itself: the host is unreachable, keep the previous index
                # One unreadable folder (permissions, macOS privacy, a Windows junction) is skipped, but only
                # while the root still answers: a host that went away mid-walk (asleep, network) must fail the
                # build so the previous index stays, instead of being replaced by the part walked so far.
                rc("operations/list", {"fs": fs, "remote": "", "opt": {"noMimeType": True, "dirsOnly": True}}, timeout=30)
                continue  # the root answered: only this folder is unreadable (macOS privacy alone denies dozens)

            for e in got.get("list") or []:
                rel = f"{d}/{e['Name']}" if d else e["Name"]
                is_dir = bool(e.get("IsDir"))
                yield rel, is_dir, max(0, e.get("Size") or 0), parse_time(e.get("ModTime") or "")
                if is_dir and not skip(e["Name"]) and not (prune and prune(rel)):
                    queue.append(rel)  # blocked folders (prune) are never listed, e.g. Windows junction loops
    return gen
