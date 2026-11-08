"""filehub: an upload's if_match precondition (the 文件 page's note editor: a save never clobbers an edit
made meanwhile in Obsidian, by Syncthing or by an agent). Local storages for real; SFTP with rclone's rc
answers faked. No rclone binary needed."""
import http.client
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import filehub as F


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


class IfMatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = F.Server(("127.0.0.1", 0), F.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.a = os.path.join(self.tmp, "a")
        os.makedirs(self.a)
        F.STORAGES.clear()
        F.STORAGES.update({"a": {"id": "a", "type": "local", "root": self.a, "readonly": False, "kind": "data"}})
        F.open_db(os.path.join(self.tmp, "state", "fh.db"))
        write(os.path.join(self.a, "notes", "n.md"), "v1")
        self.s = F.STORAGES["a"]

    def tearDown(self):
        F.DB.close()
        F.DB = None
        shutil.rmtree(self.tmp)

    def trashed(self):
        t = os.path.join(self.a, ".trash")
        return sorted(read(os.path.join(dp, f)) for dp, _, fs in os.walk(t) for f in fs)

    def touch_later(self, path, text):
        """Change the file the way another writer would (a later mtime, maybe the same size)."""
        st = os.stat(path)
        write(path, text)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    def test_version(self):
        v = F.file_version(self.s, "notes/n.md")
        st = os.stat(os.path.join(self.a, "notes", "n.md"))
        self.assertEqual(v, f"{st.st_mtime_ns}-2")
        with self.assertRaises(FileNotFoundError):
            F.file_version(self.s, "notes/missing.md")
        with self.assertRaises(FileNotFoundError):  # a folder has no version
            F.file_version(self.s, "notes")

    def test_match_writes(self):
        v = F.file_version(self.s, "notes/n.md")
        new = F.upload(self.s, "notes/n.md", 2, io.BytesIO(b"v2"), True, "t", if_match=v)
        self.assertEqual(read(os.path.join(self.a, "notes", "n.md")), "v2")
        self.assertEqual(new, F.file_version(self.s, "notes/n.md"))
        self.assertEqual(self.trashed(), ["v1"])  # the replaced version went to the trash as usual
        # The returned version is the one the next save must name.
        F.upload(self.s, "notes/n.md", 2, io.BytesIO(b"v3"), True, "t", if_match=new)
        self.assertEqual(read(os.path.join(self.a, "notes", "n.md")), "v3")

    def test_mismatch_writes_nothing(self):
        p = os.path.join(self.a, "notes", "n.md")
        v = F.file_version(self.s, "notes/n.md")
        self.touch_later(p, "v9")  # same size, later mtime: someone saved in Obsidian meanwhile
        with self.assertRaises(F.Stale) as c:
            F.upload(self.s, "notes/n.md", 2, io.BytesIO(b"v2"), True, "t", if_match=v)
        self.assertEqual(c.exception.current, F.file_version(self.s, "notes/n.md"))
        self.assertEqual(read(p), "v9")
        self.assertEqual(sorted(os.listdir(os.path.join(self.a, "notes"))), ["n.md"])  # no .part left
        self.assertFalse(os.path.exists(os.path.join(self.a, ".trash")))

    def test_deleted_since_read(self):
        v = F.file_version(self.s, "notes/n.md")
        os.unlink(os.path.join(self.a, "notes", "n.md"))
        with self.assertRaises(F.Stale) as c:
            F.upload(self.s, "notes/n.md", 2, io.BytesIO(b"v2"), True, "t", if_match=v)
        self.assertIsNone(c.exception.current)
        self.assertEqual(os.listdir(os.path.join(self.a, "notes")), [])

    def test_changed_while_bytes_arrive(self):
        """The second check, just before the old file is replaced: an edit during a slow upload."""
        p = os.path.join(self.a, "notes", "n.md")
        v = F.file_version(self.s, "notes/n.md")
        test = self

        class Slow(io.BytesIO):
            def read(self, k=-1):
                buf = super().read(k)
                if buf:
                    test.touch_later(p, "xx")
                return buf

        with self.assertRaises(F.Stale):
            F.upload(self.s, "notes/n.md", 2, Slow(b"v2"), True, "t", if_match=v)
        self.assertEqual(read(p), "xx")
        self.assertEqual(sorted(os.listdir(os.path.join(self.a, "notes"))), ["n.md"])

    def test_without_precondition_unchanged(self):
        self.touch_later(os.path.join(self.a, "notes", "n.md"), "v9")
        F.upload(self.s, "notes/n.md", 2, io.BytesIO(b"v2"), True, "t")  # 仍要覆盖: no if_match
        self.assertEqual(read(os.path.join(self.a, "notes", "n.md")), "v2")

    def test_case_twin(self):
        """The precondition is checked against the existing entry in its own spelling."""
        v = F.file_version(self.s, "notes/n.md")
        F.upload(self.s, "notes/N.md", 2, io.BytesIO(b"v2"), True, "t", if_match=v)
        self.assertEqual(os.listdir(os.path.join(self.a, "notes")), ["N.md"])

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        c.request(method, path, body=body, headers={"X-Filehub-User": "tester"})
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, r.headers, raw

    def test_http(self):
        p = os.path.join(self.a, "notes", "n.md")
        code, h, raw = self.call("GET", "/file?s=a&p=notes/n.md")
        self.assertEqual((code, raw), (200, b"v1"))
        etag = h["ETag"]
        self.assertEqual(etag, f'"{F.file_version(self.s, "notes/n.md")}"')
        code, h, _ = self.call("GET", "/file?s=a&p=notes/n.md", None)
        self.assertEqual(h["ETag"], etag)  # stable while the file is
        v = etag.strip('"')
        q = f"/upload?s=a&p=notes&name=n.md&overwrite=1&if_match={v}"
        # Mismatch: 409 stale, nothing written, the current version in the answer.
        self.touch_later(p, "v9")
        code, _, raw = self.call("PUT", q, b"mine")
        out = json.loads(raw)
        self.assertEqual((code, out["stale"]), (409, True))
        self.assertEqual(out["version"], F.file_version(self.s, "notes/n.md"))
        self.assertEqual(read(p), "v9")
        audit = [(e["action"], e["result"]) for e in F.audit_view(None)]
        self.assertIn(("upload", "refused"), audit)
        # Match: 200 and the new version, equal to the next ETag.
        code, _, raw = self.call("PUT", f"/upload?s=a&p=notes&name=n.md&overwrite=1&if_match={out['version']}", b"mine")
        out = json.loads(raw)
        self.assertEqual(code, 200, out)
        self.assertEqual(read(p), "mine")
        code, h, raw = self.call("GET", "/file?s=a&p=notes/n.md")
        self.assertEqual(h["ETag"], f'"{out["version"]}"')
        # An empty file asked for a range (the editor's read) still says its version.
        write(os.path.join(self.a, "notes", "e.md"), "")
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        c.request("GET", "/file?s=a&p=notes/e.md", headers={"X-Filehub-User": "t", "Range": "bytes=0-99"})
        r = c.getresponse()
        r.read()
        c.close()
        self.assertIn(r.status, (200, 416))
        self.assertEqual(r.headers["ETag"], f'"{F.file_version(self.s, "notes/e.md")}"')
        # Deleted meanwhile: 409 stale with no version.
        os.unlink(p)
        code, _, raw = self.call("PUT", f"/upload?s=a&p=notes&name=n.md&overwrite=1&if_match={v}", b"x")
        self.assertEqual((code, json.loads(raw)["version"]), (409, None))
        self.assertFalse(os.path.exists(p))


class SftpVersion(unittest.TestCase):
    """Over SFTP the version comes from rclone's operations/stat; the precondition logic is shared."""

    def setUp(self):
        self.s = {"id": "box", "type": "sftp", "host": "h", "user": "u", "root": "/home/u"}

    def test_version_from_stat(self):
        calls = []

        def rc(method, args, timeout=30):
            calls.append((method, args))
            name = args["remote"]
            if name == "n.md":
                return {"item": {"Name": "n.md", "Size": 2, "ModTime": "2026-11-07T12:00:00Z", "IsDir": False}}
            if name == "d":
                return {"item": {"Name": "d", "Size": -1, "IsDir": True}}
            return {"item": None}

        with mock.patch.object(F, "rc", rc):
            self.assertEqual(F.file_version(self.s, "notes/n.md"), "2026-11-07T12:00:00Z-2")
            self.assertEqual(calls[0], ("operations/stat", {"fs": F.fs_of(self.s, "notes"), "remote": "n.md"}))
            with self.assertRaises(FileNotFoundError):
                F.file_version(self.s, "notes/gone.md")
            with self.assertRaises(FileNotFoundError):
                F.file_version(self.s, "d")
            F.check_unchanged(self.s, "notes/n.md", "n.md", "2026-11-07T12:00:00Z-2")  # match: passes
            F.check_unchanged(self.s, "notes/n.md", "n.md", None)  # no precondition
            with self.assertRaises(F.Stale) as c:
                F.check_unchanged(self.s, "notes/n.md", "n.md", "2026-11-07T11:59:59Z-2")
            self.assertEqual(c.exception.current, "2026-11-07T12:00:00Z-2")
            with self.assertRaises(F.Stale):
                F.check_unchanged(self.s, "notes/gone.md", None, "2026-11-07T12:00:00Z-2")

    def test_sftp_upload_refused_before_rcat(self):
        """A stale precondition stops an SFTP upload before rclone rcat starts (nothing sent, nothing written)."""
        with mock.patch.object(F, "clash_entry", return_value=("file", "n.md")), \
             mock.patch.object(F, "file_version", return_value="new-2"), \
             mock.patch.object(F.subprocess, "Popen") as popen, mock.patch.object(F, "forget"):
            with self.assertRaises(F.Stale):
                F.upload(self.s, "notes/n.md", 2, io.BytesIO(b"v2"), True, "t", if_match="old-2")
            popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
