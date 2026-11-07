"""filehub phase 4 index (filehub_index.py): build, search, space, incremental updates. No network."""
import os
import shutil
import tempfile
import unittest

import filehub_index as X


def blocked(rel, is_dir=False):
    """Like filehub.blocked(): every component but the last is a folder; the last one is if is_dir."""
    parts = rel.lower().split("/")
    folders = parts if is_dir else parts[:-1]
    return any(p in (".ssh", ".env") for p in parts) or "secrets.md" in folders


class Index(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "root")
        tree = {"photos/2025/beach.JPG": 300, "photos/2025/notes.txt": 5, "docs/Report Q3.pdf": 1000,
                "docs/report-draft.md": 20, "proj/node_modules/x/index.js": 999, "proj/app.py": 50,
                ".ssh/id_rsa": 7, "proj/.env": 3, "a.go": 1}
        for rel, size in tree.items():
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(b"x" * size)
        os.symlink("/etc", os.path.join(self.root, "etc-link"))
        self.ix = X.Index(os.path.join(self.tmp, "state", "index.db"))
        self.assertTrue(self.ix.build("nas", X.walk_local(self.root), blocked))

    def tearDown(self):
        self.ix.close()
        shutil.rmtree(self.tmp)

    def paths(self, q, **kw):
        return [r["path"] for r in self.ix.search(q, **kw)]

    def test_search(self):
        self.assertEqual(set(self.paths("report")), {"docs/Report Q3.pdf", "docs/report-draft.md"})  # any case
        self.assertEqual(self.paths("report pdf"), ["docs/Report Q3.pdf"])                            # all words
        self.assertEqual(self.paths("beach"), ["photos/2025/beach.JPG"])
        self.assertIn("a.go", self.paths("go"))                                                       # short word: LIKE
        self.assertEqual(self.paths("photos"), ["photos"])                                            # folders too
        for hidden in ("index", "id_rsa", "env", "passwd"):                                           # skipped, blocked, links
            self.assertEqual(self.paths(hidden), [], hidden)
        self.assertEqual(self.paths("report", storages=["other"]), [])

    def test_space(self):
        sp = self.ix.space("nas")
        self.assertEqual(sp["bytes"], 300 + 5 + 1000 + 20 + 50 + 1)  # no node_modules, no credentials
        self.assertEqual([i["name"] for i in sp["items"][:2]], ["docs", "photos"])
        self.assertEqual(sp["largest"][0]["path"], "docs/Report Q3.pdf")
        self.assertEqual(self.ix.space("nas", "photos")["bytes"], 305)

    def test_incremental(self):
        self.ix.add("nas", "photos/2025/sunset.png", False, 400)
        self.assertEqual(self.paths("sunset"), ["photos/2025/sunset.png"])
        self.assertEqual(self.ix.space("nas", "photos")["bytes"], 705)
        self.ix.remove("nas", "photos")
        self.assertEqual(self.paths("beach"), [])
        self.assertEqual(self.ix.space("nas")["bytes"], 1000 + 20 + 50 + 1)

    def test_refresh_subtree(self):
        os.makedirs(os.path.join(self.root, "docs", "new", "deep"))
        with open(os.path.join(self.root, "docs", "new", "deep", "copied-plan.pdf"), "wb") as f:
            f.write(b"x" * 70)
        self.ix.refresh("nas", "docs/new", "dir", X.walk_local(os.path.join(self.root, "docs", "new")), blocked)
        self.assertEqual(self.paths("copied"), ["docs/new/deep/copied-plan.pdf"])
        self.assertEqual(self.ix.space("nas", "docs")["bytes"], 1000 + 20 + 70)
        self.ix.refresh("nas", "docs/new", None, None, blocked)  # gone (moved away)
        self.assertEqual(self.paths("copied"), [])
        self.assertEqual(self.ix.space("nas", "docs")["bytes"], 1020)

    def test_rclone_walk_skips_unreadable_folder(self):
        tree = {"": [("ok", True), ("locked", True), ("a.txt", False)], "ok": [("b.txt", False)]}

        def rc(method, args, timeout=30):
            if args["remote"] not in tree:
                raise IOError("permission denied")
            return {"list": [{"Name": n, "IsDir": d, "Size": 5} for n, d in tree[args["remote"]]]}
        got = [r for r, *_ in X.walk_rclone(rc, "h:/", lambda t: 0)()]
        self.assertEqual(sorted(got), ["a.txt", "locked", "ok", "ok/b.txt"])
        tree.pop("")
        with self.assertRaises(IOError):  # the root unreadable: the whole walk fails (old index kept)
            list(X.walk_rclone(rc, "h:/", lambda t: 0)())

    def test_walk_prunes_blocked_folders(self):
        tree = {"": [("AppData", True), ("docs", True)], "AppData": [("Application Data", True)],
                "AppData/Application Data": [("Application Data", True)], "docs": [("a.txt", False)]}
        seen = []

        def rc(method, args, timeout=30):
            seen.append(args["remote"])
            return {"list": [{"Name": n, "IsDir": d, "Size": 1} for n, d in tree.get(args["remote"], [])]}
        list(X.walk_rclone(rc, "h:/", lambda t: 0, prune=lambda rel: "application data" in rel.lower())())
        self.assertNotIn("AppData/Application Data", seen)  # never listed
        self.assertIn("docs", seen)
        listed = [r for r, *_ in X.walk_local(self.root, prune=lambda rel: rel == "photos")()]
        self.assertFalse(any(r.startswith("photos/") for r in listed))

    def test_rclone_walk_host_lost_midway_fails(self):
        tree = {"": [(f"d{i}", True) for i in range(5)]}
        calls = {"n": 0}

        def rc(method, args, timeout=30):
            calls["n"] += 1
            if calls["n"] > 2:  # the host went to sleep after the first folder
                raise IOError("connection refused")
            return {"list": [{"Name": n, "IsDir": d, "Size": 0} for n, d in tree.get(args["remote"], [])]}
        with self.assertRaises(IOError):
            list(X.walk_rclone(rc, "h:/", lambda t: 0)())

    def test_folder_judged_as_folder(self):
        os.makedirs(os.path.join(self.root, "docs", "secrets.md"))
        with open(os.path.join(self.root, "docs", "secrets.md", "inner.txt"), "w") as f:
            f.write("x")
        self.ix.build("nas", X.walk_local(self.root, prune=lambda r: blocked(r, True)), blocked)
        self.assertEqual(self.paths("secrets"), [])  # the folder row itself is dropped, not only its contents
        self.assertEqual(self.paths("inner"), [])

    def test_failed_walk_keeps_old_index(self):
        def broken():
            yield "x", False, 1, 0
            raise OSError("host down")
        self.assertFalse(self.ix.build("nas", broken, blocked))
        self.assertEqual(self.paths("beach"), ["photos/2025/beach.JPG"])
        st = {r["storage"]: r for r in self.ix.status()}["nas"]
        self.assertIn("host down", st["error"])


if __name__ == "__main__":
    unittest.main()
