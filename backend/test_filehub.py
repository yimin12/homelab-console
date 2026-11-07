"""filehub path policy (filehub.py). No network."""
import os
import tempfile
import unittest

import filehub as F


class Policy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        F.STORAGES.clear()
        F.STORAGES.update({"nas": {"id": "nas", "type": "local", "root": self.tmp.name},
                           "box": {"id": "box", "type": "sftp", "host": "h", "user": "u", "root": "/home/u"}})

    def tearDown(self):
        self.tmp.cleanup()

    def test_blocked(self):
        for p in [".ssh", ".ssh/id_ed25519", "a/b/.env", ".env.local", ".homelab", ".claude/.credentials.json",
                  ".codex/auth.json", "Library/Keychains/login.keychain-db", "x/server.pem", ".config/gh/hosts.yml",
                  "AppData/Roaming/Microsoft/Credentials/abc", "Application Data/Microsoft/Credentials/x",
                  "AppData/Local/Microsoft/Vault/x", "Local Settings/foo", "proj/terraform.tfstate", ".aws/config", ".kube/config"]:
            self.assertTrue(F.blocked(p), p)
        for p in ["", "Documents/report.pdf", "projects/env/readme.md", "photos/2025/a.jpg", ".config/nvim/init.lua"]:
            self.assertFalse(F.blocked(p), p)

    def test_resolve(self):
        self.assertEqual(F.resolve("nas", "/a/../b/")[1], "b")
        self.assertEqual(F.resolve("nas", "../../etc/passwd")[1], "etc/passwd")  # clamped to the root
        self.assertEqual(F.resolve("box", "")[1], "")
        with self.assertRaises(ValueError):
            F.resolve("nope", "x")
        with self.assertRaises(PermissionError):
            F.resolve("box", "projects/app/.env")
        self.assertEqual(F.remote(F.STORAGES["box"], "a/b"), ("box:/home/u", "a/b"))

    def test_nested_and_rc_files(self):
        for p in ["backup/.local/share/keyrings/login.keyring", "a/b/c/.config/gh/hosts.yml", "home/x/.ssh/id_rsa",
                  "proj/.git/config", ".bashrc", "old/.zshrc", ".claude/settings.json"]:
            self.assertTrue(F.blocked(p), p)
        self.assertEqual(F.resolve("box", "..foo")[1], "..foo")
        self.assertEqual(F.parse_time("2026-11-07T12:00:00.123456789Z"), 1794052800)
        self.assertEqual(F.parse_time("2026-11-07T07:00:00-05:00"), 1794052800)
        self.assertEqual(F.parse_time("garbage"), 0)

    def test_windows_tricks(self):
        for p in [".kube./config", ".netrc.", ".git-credentials::$DATA", "KUBE~1/config", "a/ /b", "docs/..."]:
            with self.assertRaises(ValueError, msg=p):
                F.resolve("box", p)
        for p in [".bash_history", ".zsh_history", ".config/rclone/rclone.conf", "Chrome/Default/Login Data"]:
            self.assertTrue(F.blocked(p), p)

    def test_symlink_in_middle_refused(self):
        root = self.tmp.name
        os.makedirs(os.path.join(root, "real"))
        open(os.path.join(root, "real", "f.txt"), "w").close()
        os.symlink("/", os.path.join(root, "x"))
        os.symlink(os.path.join(root, "real"), os.path.join(root, "r"))
        F.check_no_links(F.STORAGES["nas"], "real/f.txt", want_dir=False)
        for p in ["x/etc/passwd", "r/f.txt"]:
            with self.assertRaises(FileNotFoundError, msg=p):
                F.check_no_links(F.STORAGES["nas"], p, want_dir=False)
        with self.assertRaises(FileNotFoundError):
            F.list_dir(F.STORAGES["nas"], "x/etc", hidden=False)

    def test_sftp_path_must_be_listed(self):
        F.LISTING.clear()
        tree = {"/home/u": [("docs", True)], "/home/u/docs": [("a.pdf", False)]}  # rclone omits symlinks
        orig = F.rc
        F.rc = lambda method, args, timeout=30: {"list": [{"Name": n, "IsDir": d} for n, d in
                                                          tree.get(args["fs"].split(":", 1)[1] + ("/" + args["remote"] if args["remote"] else ""), [])]}
        try:
            F.check_no_links(F.STORAGES["box"], "docs/a.pdf", want_dir=False)
            with self.assertRaises(FileNotFoundError):  # k -> ~/.kube is a link: not in the listing
                F.check_no_links(F.STORAGES["box"], "k/config", want_dir=False)
            with self.assertRaises(FileNotFoundError):  # a directory asked for as a file
                F.check_no_links(F.STORAGES["box"], "docs", want_dir=False)
        finally:
            F.rc = orig

    def test_list_local_hides_dotfiles_blocked_and_links(self):
        root = self.tmp.name
        os.makedirs(os.path.join(root, "docs"))
        os.makedirs(os.path.join(root, ".ssh"))
        for name in ("a.txt", ".hidden", ".env", "id_rsa"):
            open(os.path.join(root, name), "w").close()
        os.symlink("/etc", os.path.join(root, "etc-link"))
        names = [e["name"] for e in F.list_dir(F.STORAGES["nas"], "", hidden=False)]
        self.assertEqual(names, ["docs", "a.txt"])
        names = [e["name"] for e in F.list_dir(F.STORAGES["nas"], "", hidden=True)]
        self.assertEqual(names, ["docs", ".hidden", "a.txt"])


if __name__ == "__main__":
    unittest.main()
