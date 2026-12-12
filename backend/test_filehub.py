"""filehub (filehub.py): path policy and phase-3 writes against temporary local storages.

The transfer tests (copy/move jobs) need an rclone binary: $RCLONE or rclone on PATH; they are skipped
without one (the CI runner has none; run them locally or in the image)."""
import datetime
import http.client
import io
import json
import sys
import http.server
import os
import urllib.parse
import posixpath
import re
import shutil
import socket
import tempfile
import threading
import time
import queue
import sqlite3
import unittest
import zipfile
from unittest import mock

import filehub as F


SAVE_JOB = F.save_job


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

    def test_skill_folders_readable_not_writable(self):
        """The 上下文 page opens skills here: only the skill folders inside .claude / .codex, read-only."""
        F.STORAGES["box"]["readonly"] = False  # a writable home: the folders are read-only all the same
        F.STORAGES["box"]["home"] = True
        dirs = [".claude/skills", ".claude/skills/grill-me", ".claude/skills/x/references", ".codex/skills/paper"]
        ok = dirs + [".claude/skills/grill-me/SKILL.md",
              ".claude/skills/x/references/api.md", ".claude/skills/synced/id/docx/SKILL.md", ".codex/skills/paper/SKILL.md",
              ".claude/skills/x/scripts/run.py", ".claude/skills/x/scripts/run.sh", ".claude/skills/x/assets/logo.png",
              ".claude/plugins/cache/obsidian-skills/obsidian/1.0.1/skills/defuddle/SKILL.md",
              ".claude/plugins/synced/49f9_a8ab/engineering~g2/skills/debug/SKILL.md"]
        for p in ok:
            self.assertFalse(F.blocked(p, is_dir=p in dirs, home=True), p)
            if p.startswith((".claude", ".codex")):  # not on other storages (a vault's .claude), nor for app.py
                self.assertTrue(F.blocked(p, is_dir=p in dirs), p)
            self.assertTrue(F.write_blocked(p), p)  # never written, created, renamed, moved or trashed
            self.assertEqual(F.resolve("box", p)[1], p)
            with self.assertRaises(F.WriteBlocked):
                F.resolve_write("box", p)
        for p in [".claude", ".claude/settings.json", ".claude/.credentials.json", ".claude/projects/-x/s.jsonl",
                  ".claude/history.jsonl", ".claude/plugins", ".claude/plugins/installed_plugins.json",
                  ".claude/plugins/cache/m/p/1.0", ".claude/plugins/cache/m/p/1.0/hooks/hook.sh",
                  ".claude/plugins/cache/m/p/1.0/.mcp.json", ".claude/plugins/marketplaces/m/plugins/p/skills/s/SKILL.md",
                  ".claude/plugins/synced/id/p/agents/a.md", ".claude/skills-backup/x/SKILL.md", ".codex", ".codex/auth.json",
                  ".codex/sessions/a.jsonl",
                  # exact spelling and anchored at the root only
                  ".Claude/skills/x/SKILL.md", ".claude/Skills/x/SKILL.md", ".CODEX/skills/x/SKILL.md", "old/.claude/skills/x/SKILL.md",
                  # every other rule still applies inside a skill folder, and to the "*" folder names
                  ".claude/skills/x/.env", ".claude/skills/x/.git/config", ".claude/skills/x/secrets/a.md",
                  ".claude/skills/x/api_token.txt", ".claude/skills/.ssh/id_ed25519", ".claude/skills/x/.claude/agents/a.md",
                  ".claude/skills/x/.codex/notes.md", ".claude/skills/x/api_token.sh",
                  ".claude/plugins/cache/.ssh/p/1.0/skills/s/SKILL.md", ".claude/plugins/synced/id/.aws/skills/s/SKILL.md",
                  ".codex/skills/x/credentials.json",
                  # state a skill keeps beside SKILL.md: only docs, code and media files are shown there
                  ".claude/skills/x/.mcp.json", ".claude/skills/x/settings.local.json", ".claude/skills/x/history.jsonl",
                  ".codex/skills/x/a.JSONL", ".claude/plugins/synced/a/b/skills/c/settings.json",
                  ".claude/skills/demo-skill/data/session/example.json", ".claude/skills/x/cookies.txt",
                  ".claude/skills/x/profile/Local State", ".claude/skills/x/profile/Default/History", ".claude/skills/x/oauth.yaml",
                  ".claude/skills/x/state.db", ".claude/skills/x/vocab.json", ".claude/skills/x/SKILL.md.bak",
                  # the same in the folders the links point to, whatever the case or Unicode spelling
                  ".agents/skills/x/data/state.json", ".Agents/Skills/x/state.json", ".agents/ſkills/x/state.json",
                  "claude-config/skills/x/.mcp.json", "Claude-Config/skills/x/session.json",
                  "agent-skills/skills/agent-reach/state.json", ".cache/agent-skills/vendor/grilling@f551b6e0d219/data/history.jsonl",
                  "agent-skills/skills/x/agents/openai.yaml", ".cache/agent-skills/local-edits-20261211-0300.patch",
                  ".cache/agent-skills/vendor/x@1/.mcp.json", "Agent-Skills/Skills/x/session.json",
                  # the folders install.py moved aside, whole (Fable 2026-12-11), in their copies' spellings too
                  ".agent-skills-archive", ".agent-skills-archive/2000-01-01/claude/demo-skill/data/session/example.json",
                  ".agent-skills-archive/2000-01-01/claude/x/SKILL.md", ".Agent-Skills-Archive.bak/x/SKILL.md",
                  # copies of the agent and skill folders hold the same state (code-review 2026-12-11)
                  ".agents.bak/skills/x/state.json", "claude-config (1)/skills/x/.mcp.json", "agent-skills copy/skills/x/session.json",
                  "agent-skills.old/vendor/x@1/state.json", "Copy of .agents/skills/x/state.json", "p/.agents/skills.bak/x/state.json",
                  "claude-config/skills 2/x/state.json", "agent-skills 副本/skills/x/state.json", "Agent-Skills-OLD/Skills/x/a.db",
                  "agent-skills.bak /skills/x/state.json", "agent-skills\u00a0(2)/vendor/v/state.json", ".agents2/skills/x/state.json",
                  "agent-skills~/skills/y/state.json", ".agents.~1~/skills/y/state.json",  # `mv -b` backups
                  # read as rclone does too: ſ is s, a trailing Unicode blank, no NFKC for a "㈱" in a mark
                  "p/agent-\u017fkills (\u3231Foo conflicted copy)/skills/x/state.json",
                  "p/agent-skills (\u3231Foo conflicted copy)\u00a0/skills/x/state.json",
                  # the skills archived by hand on the MacBook
                  ".agents/skills-archive/demo-skill/data/session/example.json", "claude-config/archive/skills/x/state.json",
                  "claude-config/archive/x.db",
                  # the rest of the name rules, through a ſ (U+017F, "s" on APFS) as well
                  ".ſſh/config", ".claude/ſkills/x/SKILL.md", "ſecrets/a.md"]:
            self.assertTrue(F.blocked(p, home=True), p)
        self.assertFalse(F.blocked("data/history.jsonl"))  # only inside skill folders
        for p in ["notes/skills.bak/x/state.json", "agents.bak/skills/x/state.json", "my-agent-skills/skills/x/state.json",
                  ".agents.bak/skills/x/SKILL.md", "agent-skills.bak/README.md", "claude-config (1)/settings.json",
                  "agent-skills.bak/skills/x/scripts/run.sh", ".agents/skills-archive/x/SKILL.md",
                  # a file named like a skill folder's copy is not one: rclone's rule needs a "/" after the folder
                  "proj/agent-skills/skills.zip", "proj/claude-config/skills.tar.gz",
                  # an agent folder's archive-style name is an ordinary folder, as write_blocked() reads it (Fable)
                  "agent-skills.zip/skills/x/state.json", "claude-config.dist/skills/x/state.json", ".agents.txt/skills/x/a.db"]:
            self.assertFalse(F.blocked(p, False), p)
        for p in ["agent-skills.zip", "claude-config.dist", ".agents.txt", "claude-config.part"]:
            self.assertFalse(F.write_blocked(p), p)
        # claude-config/archive whole: its agents' docs show, anything else in it is a skill's state
        for p, want in [("claude-config/archive/agents/x.md", False), ("claude-config/archive/README.md", False),
                        ("claude-config/archive/settings.json", True), ("claude-config.old/archive (1)/skills/x/state.json", True),
                        ("notes/archive/settings.json", False)]:
            self.assertEqual(F.blocked(p, False), want, p)
        self.assertTrue(F.in_skill_dir(["proj", "claude-config", "archive"], any_case=True, anywhere=True))  # copied as one
        deep = ["a"] * 30000 + ["agent-skills.bak"]
        t = time.monotonic()
        self.assertTrue(F.write_blocked("/".join(deep)))
        self.assertFalse(F.in_skill_dir(deep, any_case=True, anywhere=True))
        self.assertLess(time.monotonic() - t, 5)  # linear in depth (code-review 2026-12-11: 47 s)
        self.assertTrue(F.blocked(".claude/skills.bak/x/SKILL.md", False, home=True))  # .claude: only its own skills folder
        self.assertTrue(F.blocked(".claude/skills", False, home=True))  # a file there is in .claude, not in a skill folder
        self.assertTrue(F.blocked(".codex/skills", False, home=True))
        self.assertFalse(F.blocked(".claude/skills", True, home=True))  # the folder itself is the skill folder
        self.assertFalse(F.blocked(".claude/skills/x/SKILL.md", False, home=True))

        for p in [".agents/skills/x/requirements.txt", "claude-config/skills/x/LICENSE",
                  "claude-config/skills/x/Makefile",  # what skills ship beside SKILL.md
                  "agent-skills/skills/autosearch/SKILL.md", "agent-skills/skills/x/scripts/run.sh",
                  ".cache/agent-skills/vendor/grilling@f551b6e0d219/SKILL.md", "agent-skills/README.md", "agent-skills/install.py"]:
            self.assertFalse(F.blocked(p, False), p)
        for p in [".agents/skills/x/state.json", ".agents/skills/x/.mcp.json", ".agents/skills/x/NOTES", ".agents/skills/x/token.txt",
                  ".agents/skills/x/agents/openai.yaml", ".agents/skills/x/pyproject.toml", ".agents/skills/x/README.session",
                  "p/claude-config/skills/x/Makefile.state.json"]:
            self.assertTrue(F.blocked(p, False), p)
        for p in ["a\nb.md", "id_rsa\n", "notes/x\ty.py", "dir\x7f/a.md"]:  # control characters: Python and RE2 disagree
            self.assertTrue(F.blocked(p), repr(p))
        # folders named for credential files are hidden; ordinary folders that only look like a blocked file are not
        for p in [".envs/.production/.postgres", "kubeconfig/prod.yaml", ".directory_history/home/u/history", "my.env.d/a.txt", ".env.d/db.conf"]:
            self.assertTrue(F.blocked(p), p)
        for p in ["prices/AAPL.csv", "chat/2026.md", "web/node_modules/cookie/index.js",
                  "web/src/cookie/consent.tsx", "web/src/use-cookies.ts", "web/src/cookies.py",
                  "proj/cookiecutter.json", "k8s/kubeconfig.go", "k8s/kubeconfig_test.py", "talos/talos.md",
                  "a/notes copy.md", "a/report 2.pdf", "a/photo (1).jpg", "a/Cookies (\u0661)", "a/valid_ids.py", "a/k3s.md",
                  "a/authors copy.json", "a/rsa.py", "a/copy of notes.txt", "a/cookbook.json", "a/Cookies.md", "a/report(1).pdf",
                  "a/x.tar.gz", "a/photo.7z"]:  # RE2's [0-9] is ASCII, so Python's too
            self.assertFalse(F.blocked(p), p)
        for p in ["cookies/site.json", "Downloads/cookies/youtube.txt", "Library/Cookies/HSTS.plist",
                  "Recipes/Cookies/chocolate chip.md", "web/node_modules/cookies/index.js",  # accepted false positives
                  "Downloads/www.youtube.com_cookies (1).txt", "a/youtube cookies.txt", "a/cookies copy.txt", "a/cookies.txt.bak",
                  "Chrome/Default/Extension Cookies", "Chrome/Default/Account Web Data-journal", "Downloads/kubeconfig.yaml",
                  "Downloads/homelab-kubeconfig.yaml", "homelab/k3s.yaml", "backup/id_rsa.bak", "deploy/id_ed25519_github",
                  "Downloads/id_rsa (1)", ".ssh2/id_ed25519_sk", "talos/talosconfig",
                  "cookies.old/readme.txt", "a/fortunecookies.txt", "a/mycookies.txt",  # accepted false positives too
                  "a/Cookies (1)", "a/Cookies.bak", "a/cookies.sqlite.bak", "a/Login Data.bak", "a/cookies.txt.1", "a/cookies.txt.orig",
                  "a/cookies.txt~", "a/cookies.zip", "a/k3s.yaml.bak", "a/rke2.yaml.bak", "a/talosconfig.yaml", "a/kubeconfig~",
                  "a/kubeconfig2", "a/kube_config_cluster.yml", "a/id_rsa2", "Backups/cookies.db/000003.log",
                  "x/Safari.binarycookies/data", "yt/www.youtube.com_cookies.txt/netscape", "a/x\ufffd.md", "a/" + "x" * 256,
                  "a/" + "\ufdfa" * 255,  # 255 characters that NFKC makes 4590
                  "a/Cookies copy", "a/Cookies 2", "a/Cookies - Copy", "a/Login Data - Copy", "a/Web Data copy", "a/cookies (1).sqlite",
                  "a/cookies copy.sqlite", "a/cookies.sqlite3", "a/logins (1).json", "a/logins.json.bak", "a/db.kdbx.bak", "a/x.pem.bak",
                  "a/.netrc.bak", "a/auth.json.bak", "a/terraform.tfvars.bak", "a/.zsh_history.bak", "a/talosconfig2", "a/k3s (1).yaml",
                  "a/auth copy.json", "a/cookies 2.sqlite", "a/k3s - Copy.yaml", "a/cookies - Copy.sqlite", "a/logins 2.json",
                  "a/wg0 copy.conf", "a/terraform copy.tfvars", "a/secrets 2.yaml", "a/wallet (1).dat", "a/github_id_rsa",
                  "a/deploy-id_ed25519", "a/k3s-homelab.yaml", "a/homelab-k3s.yaml", "a/rke2_prod.yml",
                  "a/auth (copy).json", "a/auth (another copy).json", "a/Copy of auth.json", "a/auth copy copy.json",
                  "a/Cookies - Copy - Copy", "a/auth copy (1).json", "a/Cookies-copy", "a/Cookies_copy", "a/Cookies2", "a/auth-1.json",
                  "a/auth.json.bak.1", "a/auth.json.1.bak", "a/auth.json.bak~", "a/auth.json.new", "a/auth.json.gz",
                  "a/auth.json.2026-12-10", "a/.auth.json.swp", "a/.netrc.swp", "a/logins-backup.json", "a/terraform.tfvars.json",
                  "a/prod.auto.tfvars", "a/terraform.tfstate.1700000000.backup", "a/auth.json\u200b", "a/id_rsa\u200b",
                  "a/cr\u00adedentials.json", "a/auth.json.backup", "a/auth.json.save", "a/auth.json.tmp", "a/auth_bak.json",
                  "a/Cookies - Copy (2)", "a/auth copy 2.json", "a/.my copy.cnf", "a/terraform copy.rc", "a/.claude copy.json",
                  "a/prod.auto copy.tfvars", "a/prod.auto (1).tfvars", "a/prod.auto.bak.tfvars", "a/auth.json.tar.gz", "a/auth.json.7z",
                  "a/Cookies.7z", "a/Login Data.tar.gz", "a/auth(1).json", "a/auth (3rd copy).json", "a/auth (copy 2).json",
                  "a/auth.json.2026-12-10.bak", "a/auth.json.txt", "a/auth.json.enc", "a/auth.json.b64", "a/auth.json\ufe0f",
                  "a/auth\u034f.json", "a/id_rsa\ufe0f", "a/auth.json\u3164", "a/.netrc\u115f", "a/cookies\U000e0100.sqlite",
                  "a/auth2.json", "a/auth.json.xz", "a/auth.json.zst", "a/kubeconfigs.zip", "a/kubeconfigs.tar.gz",
                  "a/kubeconfigs.yaml", "a/my-kubeconfigs.yml", "a/kube-configs.yaml", "a/kubeconfigs",
                  # copies and archives of credential folders, and names Fable round 11 found (2026-12-10)
                  ".kube.bak/config", ".kube copy/config", ".docker.bak/config.json", ".config/gh copy/hosts.yml",
                  ".claude.bak/history.jsonl", "proj/.ssh.tar.gz", ".ssh (1)/id", ".ssh.old/id", ".gnupg_backup/x", ".codex 2/auth",
                  ".aws.zip", ".gnupg.tgz", ".claude.tar.gz", "copy of .aws/config", ".ssh 副本/id", "AppData/Microsoft/Credentials.old/x",
                  "a/auth.json.", "a/server.pem ", "a/auth.json\u00a0", "a/auth.json\u2800", "a/auth.json.rar",
                  "a/auth.sync-conflict-20261210-101010-ABCDEFG.json", "a/auth 副本.json", "a/auth - 副本.json", "a/auth - 副本 (2).json",
                  "a/Cookies - 副本", "a/Login Data - 副本", "a/logins - 副本.json", "a/.netrc 副本", "a/auth 拷贝 2.json",
                  "a/auth.json\u3000", "a/auth.json\u2003", "a/auth.json\u17b4", "a/auth.json.lz4", "a/auth.json.br", "a/auth.json.Z",
                  "a/auth.json.lzma", "a/auth.json.part", "a/auth.json.partial", "a/auth.json.crdownload",
                  "a/auth (conflicted copy 2026-12-10).json", "a/auth.1.2.3.4.json", "a/auth(copy).json",
                  # code-review round 11 (2026-12-10)
                  "AppData/Roaming/rclone/rclone.conf", "AppData/Roaming/GitHub CLI/hosts.yml",
                  "Library/Application Support/doctl/config.yaml", ".config/github-copilot/apps.json", "proj/playwright/.auth/user.json",
                  "x/rclone.conf", "x/creds.json", "x/gcp-creds.json", "x/.yarnrc.yml", "x/#.netrc#", "x/.netrc.~1~",
                  ".config.bak/gh/hosts.yml", "AppData/Microsoft.bak/Protect/x", ".local (1)/share/keyrings/x", "copy of .config/gh/hosts.yml",
                  # Fable round 12 (2026-12-10)
                  ".ssh (\uff08conflicted copy)/id", ".config (\u2474 conflicted copy)/rclone/x", ".ssh./id", ".config /gh/hosts.yml",
                  "AppData/Roaming/Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt", ".mongodb/mongosh/mongosh_repl_history",
                  ".ghc/ghci_history", ".config/psysh/psysh_history", ".local/share/pry/pry_history", "x/dot_bash_history",
                  "x/root_bash_history", "x/_bash_history", "x/node_repl_history", "AppData/Roaming/rclone/other.json", "a/auth的副本.json",
                  "a/cookie-jar.txt", "a/cookies.pkl", "Chrome/Default/Login Data For Account", "Chrome/Default/Cookies-journal",
                  "backup/ｉｄ_ｒｓａ/part1", "Recipes/christmas-cookies.txt", "Downloads/bilibili-cookies.txt", "Downloads/cookies.work.txt",
                  "Firefox/abc.default/cookies.sqlite-wal", ".directory_history/home/u/proj/history",
                  "Library/Application Support/Firefox/Profiles/abc.default/sessionstore.jsonlz4",
                  "Library/Cookies/Cookies.binarycookies", "Downloads/www.youtube.com_cookies.txt",
                  "proj/cookies.json", "Downloads/x.binarycookies", "Downloads/site.cookies.json",
                  # folders named like a credential file hide what they hold (only *_history folders are ordinary)
                  ".env/lib/site.py", "proj/.env/production", "svc/.env.production/db", "deploy/.environments/prod.yaml",
                  "backup/id_rsa/part1", "vpn/office.ovpn/ca.crt", "web data/index.html"]:
            self.assertTrue(F.blocked(p), p)
        for p in [".github/workflows/ci.yml", ".gitignore", "repos/foo.git/HEAD", "Vault copy/note.md", "Obsidian/Vault/a.md",
                  "proj/vercel.json", "proj/.git-blame-ignore-revs", "notes/meeting 副本.md", "a/...", ".config.bak/nvim/init.lua",
                  "notes/#todo#.md", "proj/increments.md", "data/history.md", "git/history/log.txt"]:
            self.assertFalse(F.blocked(p), p)  # not copies of a credential folder
        # a folder's own name is judged by the folder rules (as copies judge it)
        for p in ["Documents/price_history", "Documents/chat_history", ".local/share/fish/fish_history", "old/.python_history",
                  "x/bash_history", ".cassandra/cqlsh_history", ".local/share/lftp/rl_history", ".rlwrap/sqlplus_history",
                  "AppData/Local/clink/clink_history"]:  # every *_history, file or folder, as on main (code-review 2026-12-10)
            self.assertTrue(F.blocked(p, True), p)
            self.assertTrue(F.blocked(p, None), p)
        self.assertTrue(F.blocked("proj/cookies", True))
        self.assertTrue(F.blocked("web/node_modules/cookies", True))  # no exception below node_modules: a rename would show the jar
        for p in ["proj/kubeconfig", "proj/.envs", "proj/tokens", "proj/.env", "a/Web Data", "a/.directory_history"]:
            self.assertTrue(F.blocked(p, True), p)
        # a skills pool (nas-skills: <source>/<skill>/…): the skill-folder file rule two folders down
        self.assertTrue(F.blocked("claude/nb/data/browser_state/state.json", pool=True))
        self.assertTrue(F.blocked("plugin/p/nb/session.json", pool=True))
        for p in ["claude/nb/SKILL.md", "claude/nb/scripts/run.sh", "index.json", "claude/README.txt"]:
            self.assertFalse(F.blocked(p, pool=True), p)
        self.assertFalse(F.blocked("claude/nb/data/browser_state/state.json"))
        # a project's own skills get the same file rule; a combining accent does not unhide a password manager
        self.assertTrue(F.blocked("project/foo/.agents/skills/nb/data/browser_state/state.json"))
        self.assertFalse(F.blocked("project/foo/.agents/skills/nb/SKILL.md"))
        self.assertTrue(F.write_blocked("project/foo/.agents/skills/nb/SKILL.md"))
        self.assertTrue(F.blocked("Library/Application Support/Bitwarden\u0301/data.json"))
        self.assertFalse(F.skill_ext_ok("x.sh\n"))
        self.assertFalse(F.blocked("claude-config/settings.json"))  # readable (not writable, below)
        self.assertFalse(F.blocked(".claude/skills/x/data", is_dir=None, home=True))  # a folder or a file: the read decides
        self.assertEqual(F.resolve("box", ".claude/skills/x/scripts")[1], ".claude/skills/x/scripts")
        with self.assertRaises(F.Blocked):
            F.resolve("box", ".claude/skills/../settings.json")
        with self.assertRaises(F.Blocked):
            F.resolve("box", ".codex/skills/../auth.json")
        for p in [".CLAUDE/SKILLS/x", ".claude/skills", ".codex/skills/new", ".claude/plugins/synced/a/b/skills/c/x.py",
                  # where the skills linked from ~/.claude/skills really live (Codex reads it too): readable, not writable
                  ".agents/skills", ".agents/skills/linear/SKILL.md", "proj/.agents/skills/x/run.sh",
                  # Claude Code's config those links lead into (settings.json hooks run commands)
                  "claude-config", "claude-config/settings.json", "claude-config/skills/x/SKILL.md", "CLAUDE-CONFIG/agents/a.md",
                  # fold()ed like the disk: ſ is s, ﬁ is fi
                  ".agents/ſkills", ".agents/ſkills/x/SKILL.md", "Library/LaunchAgentſ/x.plist", ".config/ﬁsh/config.fish",
                  # NTFS upper-cases to compare: ı is I there
                  ".agents/skılls/evil/SKILL.md", "claude-confıg/settings.json", ".confıg/systemd/user/x.service",
                  # all of .agents: its lock file says where `npx skills update` installs from, and renaming or
                  # trashing .agents would take the skills along
                  ".agents", ".agents/.skill-lock.json", ".agents/skills-archive/x/SKILL.md",
                  # the agent-skills checkout every node pulls and runs (install.py, bin/), and its vendor cache
                  "agent-skills", "agent-skills/install.py", "agent-skills/bin/x", "agent-skills/skills/x/SKILL.md",
                  ".cache/agent-skills", ".cache/agent-skills/lock", ".cache/agent-skills/vendor/grilling@1/SKILL.md",
                  "Agent-Skills/skills.json",
                  # their copies: renamed out of the pattern, the skill folders in them would show their state
                  ".agents.bak", ".agents (1)/x", "claude-config.old/settings.json", "agent-skills copy/install.py",
                  "p/agent-skills-old/x", "agent-skills.bak/skills/x/SKILL.md", "Copy of claude-config", "p/.agents/skills 2/x",
                  "home/agent-skills~"]:
            self.assertTrue(F.write_blocked(p), p)
        for p in ["p/agent-skills.bak\u3000", "claude-config.old\u00a0", "agent-skills (\uff08conflicted copy)", "agent-skills.bak\uff0e",
                  "p/agent-\u017fkills (\u3231Foo conflicted copy)"]:  # in every reading blocked() hides in
            self.assertTrue(F.write_blocked(p), repr(p))
        for p in ["agents.bak/x", "my-agent-skills/x", "notes/skills.bak/x", "agent-skillset/x", "claude-configs/x",
                  # ordinary files named after an agent folder (code-review and Fable 2026-12-11)
                  "Downloads/claude-config.zip", "claude-config-backup.zip", "agent-skills.txt", "agent-skills-1.0.tar.gz",
                  ".agents.7z", "agent-skills.part", "x/agent-skills.service", "Library/Logs/agent-skills.log"]:
            self.assertFalse(F.write_blocked(p), p)
        self.assertIn("~/agent-skills", F.write_msg("agent-skills/x"))
        self.assertIn("上下文", F.write_msg(".agents/x"))
        for p in ["p/agent-skills.bak/x", ".agents (1)/x", "claude-config.old", "p/.agents.bak/skills/y"]:  # a copy: neither
            self.assertEqual(F.write_msg(p), F.COPY_WRITE_MSG, p)
        for p in [".local/bin/agent-skills.bak", "Library/LaunchAgents/claude-config.old"]:  # autostart first
            self.assertEqual(F.write_msg(p), F.WRITE_BLOCKED_MSG, p)
        self.assertFalse(F.blocked(".agents/skills/linear/SKILL.md"))
        self.assertFalse(F.write_blocked("agents/notes.md"))
        F.STORAGES["box"]["home"] = False
        with self.assertRaises(F.Blocked):  # a NAS copy of a home, a vault: .claude stays blocked whole
            F.resolve("box", ".claude/skills/grill-me/SKILL.md")
        F.STORAGES["box"].update(home=None, kind="host")  # a host's other disk (/mnt/data): not a home either
        with self.assertRaises(F.Blocked):
            F.resolve("box", ".claude/skills/grill-me/SKILL.md")
        F.STORAGES["box"]["home"] = True
        for p in [".agents/skills/linear/SKILL.md", "claude-config/settings.json", ".agents/ſkills/x"]:
            with self.assertRaisesRegex(F.WriteBlocked, "上下文", msg=p):
                F.resolve_write("box", p)
        with self.assertRaisesRegex(F.WriteBlocked, "开机自启动"):
            F.resolve_write("box", ".gitconfig")

    def test_fingerprint_covers_the_skill_rules(self):
        """A change to the skill-folder rules rebuilds the index, like any other blocklist change."""
        before = F.blocklist_fingerprint()
        orig = F.SKILL_SH
        try:
            F.SKILL_SH = orig + ("ps1",)
            self.assertNotEqual(F.blocklist_fingerprint(), before)
        finally:
            F.SKILL_SH = orig
        self.assertEqual(F.blocklist_fingerprint(), before)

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

    def test_generalised_credentials(self):
        """QA 2026-11-07: secret stores outside the old .env* pattern."""
        for p in [".orca/orcad-secret-store-ab12.json", ".config/orca/agent-hooks/endpoint.env",
                  ".config/orca/orca-secret-protection.json", ".hermes/hermes-agent/.envrc", "proj/.envrc", "deploy/prod.env",
                  "app/.env.production", "x/github_token.txt", "ci/api-key.yaml", "svc/db-password.txt", "k8s/secrets/a.yaml",
                  "x/service-account-credentials.json", "x/my.keyring", "android/release.jks", "notes/token", ".s3cfg",
                  "cfg/auth_token.json", "Library/Keychains/x", ".cloudflared/cert.json", "a/b/.config/op/config"]:
            self.assertTrue(F.blocked(p), p)
        for p in ["models/llama/tokenizer.json", "models/llama/special_tokens_map.json", "models/tokenizer_config.json",
                  "docs/secret-plan.md", "envelope.txt", "src/environment.ts", "notes/passwords-policy.md", "photos/env.jpg",
                  "x/tokens.md", "dev.envoy.yaml", "etc/passwd"]:
            self.assertFalse(F.blocked(p), p)

    def test_qa_round2_credentials(self):
        """QA round 2 (2026-11-07): each gap it found, by calling blocked() directly."""
        for p in ["Library/Group Containers/2BUA8C4S2C.com.1password/Library/Application Support/x.sqlite",
                  "Library/Group Containers/2BUA8C4S2C.com.1password", "Library/Application Support/1Password/Data/x.db",
                  "1password", "backups/1Password-export.1pux", "x/Bitwarden/data.json", "vault.kdbx",
                  "oauth_tokens.json", "x/access_token", "gcp/service-account.json", "gcp/gcloud-key.json", ".envrc.local",
                  ".env-local", ".terraformrc", ".claude.json.backup", "keys/private.asc", "x/refresh-token",
                  "cfg/github_tokens.yaml", "x/api_key", "k/key.json", "app/prod.env.bak", "x/my-secret", "putty/server.ppk",
                  "x/service_account_prod.json", "x/db.passphrase.txt", "x/secrets_backup", "x/passwords_2024",
                  "x/github_token_old", "x/credentials-old", "x/tokens_prod", "x/api_key_prod", "x/service-account-prod",
                  "x/secret-notes", "x/keys", "x/githubtoken", "x/AccessToken", "x/myPasswords", "x/mysecrets", "x/password1",
                  "x/passwords2024", "x/secret2", "x/token1", "x/gh_token2", "x/secretkey", "x/token(1)", "x/token~",
                  "x/token+old", "x/secrets,old", "x/apikey", "x/tokenized_secret"]:
            self.assertTrue(F.blocked(p), p)
        for p in ["models/llama/tokenizer.json", "models/llama/special_tokens_map.json", "models/added_tokens.json",
                  "models/tokenizer_config.json", "models/tokenizer.model", "models/vocab.json", "notes/tokens.md",
                  "docs/secret-plan.md", "envelope.txt", "src/environment.ts", "etc/passwd", "photos/env.jpg",
                  "dev.envoy.yaml", "monkey.json", "keyboard.json", "src/tokenize.py", "readme.md", "Library/Application Support/Code",
                  "nlp/tokenized/train.json", "x/openpass/a.txt", "nlp/tokenized", "Library/Secretary",
                  "x/monkeys", "x/turkey", "x/tokenizers", "photos/passport", "x/keyboard"]:
            self.assertFalse(F.blocked(p), p)
        for name in ["1password", "Bitwarden", ".envrc.local", "oauth_tokens.json", ".terraformrc", "private.asc"]:
            with self.assertRaises(F.Blocked, msg=name):  # nor can such a name be created
                F.resolve("nas", name)

    def test_qa_round3_words(self):
        """QA round 3: dotted macOS bundle names, camelCase, recovery codes, seed phrases, wallets, documents."""
        for p in ["Library/Containers/com.apple.Passwords/Data/x.db", "Library/Containers/com.apple.Passwords-Extension",
                  "Library/Group Containers/group.com.apple.Passwords/x.sqlite", "Library/Containers/com.apple.PlatformSSOToken",
                  "Library/Containers/com.apple.CryptoTokenKit.ctkd/Data/a.plist", "Passwords.xlsx", "recovery_codes.txt",
                  "2fa-recovery-codes.txt", "master-password.pdf", "wallet.dat", "seed.txt", "my-seed-phrase.docx", "mnemonic.txt",
                  "backup-codes.csv", "x/apiKey", "x/PrivateKey.json", "x/sshKeys", "secrets_backup/notes.md", "x/my.wallet",
                  "Wallets/btc.json", "x/seeds", "x/private_key.pem.txt", "tokens/readme.md", "x/ssh_keyfile.json",
                  "x/gcp_keyfile.json", "x/ssh_keyfile", "x/aws_keypair.txt", "x/my-keypair.json", "x/license_keys2.json",
                  "x/signing_key2.pem.bak", "x/master_keyring.json", "x/jwt_signing_keyset.json", "x/key(1).txt", "x/sshKeyfile",
                  "x/wallet2.dat", "x/seed~"]:
            self.assertTrue(F.blocked(p), p)
        for p in ["Library/Containers/com.apple.TextEdit/Data/x.rtf", "notes/passwords-policy.md", "notes/password-ideas.md",
                  "src/token_utils.py", "photos/seedling.jpg", "x/MacKeyboard", "x/keyboard.json", "x/monkey", "models/tokenizer.json",
                  "nlp/tokenized/train.json", "Library/Secretary/x.txt", "docs/secret-plan.md", "photos/wallet-design.png",
                  "x/turkey", "x/Keynote", "music/seeded.mp3"]:
            self.assertFalse(F.blocked(p), p)

    def test_case_changed_path_cannot_reach_a_camel_name(self):
        """CAMEL_WORDS is case-sensitive, so a path must match real names exactly: on a case-insensitive disk
        (this test's macOS tmp is one) "x/sshkeys" must not reach "x/sshKeys"."""
        root = self.tmp.name
        os.makedirs(os.path.join(root, "x"))
        open(os.path.join(root, "x", "sshKeys"), "w").close()
        self.assertTrue(F.blocked("x/sshKeys"))
        self.assertFalse(F.blocked("x/sshkeys"))  # by name alone it would pass…
        with self.assertRaises(FileNotFoundError):  # …but it does not exist under that exact name
            F.check_no_links(F.STORAGES["nas"], "x/sshkeys", want_dir=False)
        self.assertTrue(F.blocked("X/sshKeys"))  # other components' case does not matter: the name is still blocked
        with self.assertRaises(FileNotFoundError):  # Kelvin sign K (U+212A): NFKC makes it K, still refused
            F.check_no_links(F.STORAGES["nas"], "x/ssh\u212aeys", want_dir=False)
        self.assertFalse(F.blocked("x/ssh\u212aeys"))  # (by name alone it would pass)
        os.makedirs(os.path.join(root, "x", "sshKeys.py"))  # a folder: judged by the folder rules, not SAFE_EXT
        open(os.path.join(root, "x", "sshKeys.py", "a.txt"), "w").close()
        self.assertTrue(F.blocked("x/sshKeys.py/a.txt"))
        with self.assertRaises(FileNotFoundError):
            F.check_no_links(F.STORAGES["nas"], "x/sshkeys.py/a.txt", want_dir=False)
        for spelling in ("x/sshkeys.py", "x/sshKeys.py"):  # listing the folder itself, in any spelling
            with self.assertRaises(FileNotFoundError, msg=spelling):
                F.list_dir(F.STORAGES["nas"], spelling, hidden=True)
        os.makedirs(os.path.join(root, "secrets.md"))  # a folder named like a safe file: folder rules apply
        with self.assertRaises(FileNotFoundError):
            F.list_dir(F.STORAGES["nas"], "secrets.md", hidden=True)
        self.assertEqual(F.list_dir(F.STORAGES["nas"], "x", hidden=True), [])  # and the real one is never listed

    def test_case_twin_of_a_protected_file_is_never_replaced(self):
        """Upload/overwrite "sshkeys" next to a real "sshKeys": refused, and the real name is not revealed."""
        a = os.path.join(self.tmp.name, "x")
        os.makedirs(a)
        with open(os.path.join(a, "sshKeys"), "w") as f:
            f.write("secret")
        F.STORAGES["nas"].update(readonly=False, kind="data")
        try:
            for overwrite in (False, True):
                with self.assertRaises(F.Blocked) as c:
                    F.upload(F.STORAGES["nas"], "x/sshkeys", 3, io.BytesIO(b"new"), overwrite, "t")
                self.assertNotIn("sshKeys", str(c.exception))
            with open(os.path.join(a, "sshKeys")) as f:
                self.assertEqual(f.read(), "secret")
            with self.assertRaises(F.Blocked):
                F.move_to_trash(F.STORAGES["nas"], "x/sshKeys", F.trash_batch())
            os.makedirs(os.path.join(a, "sshKeys.py"))  # a protected folder named like a code file
            with self.assertRaises(F.Blocked):
                F.clash(F.STORAGES["nas"], "x/sshkeys.py")
        finally:
            F.STORAGES["nas"].pop("readonly", None)

    def test_exact_name_check_handles_unicode_forms(self):
        import unicodedata
        root = self.tmp.name
        nfd = unicodedata.normalize("NFD", "café-keynote.md")
        open(os.path.join(root, nfd), "w").close()
        if not os.path.exists(os.path.join(root, unicodedata.normalize("NFC", "café-keynote.md"))):
            self.skipTest("this filesystem does not equate Unicode forms (Linux): nothing to check")
        # The exact-spelling check must accept the NFC spelling of an NFD name (the name is not blocked).
        self.assertIsNone(F.check_no_links(F.STORAGES["nas"], unicodedata.normalize("NFC", "café-keynote.md"), want_dir=False))

    def test_file_never_serves_a_directory(self):
        """QA #3: /file on the root (or ".." clamped to it) must not list the storage."""
        with self.assertRaises(FileNotFoundError):
            F.check_no_links(F.STORAGES["nas"], "", want_dir=False)
        with self.assertRaises(FileNotFoundError):
            F.check_no_links(F.STORAGES["box"], F.resolve("box", "..")[1], want_dir=False)
        F.check_no_links(F.STORAGES["nas"], "", want_dir=True)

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

    def test_skill_folder_lists_and_reads_but_takes_no_writes(self):
        root = self.tmp.name
        F.STORAGES["nas"]["readonly"] = False
        F.STORAGES["nas"]["home"] = True
        write(os.path.join(root, ".claude", "skills", "grill-me", "SKILL.md"), "# grill")
        write(os.path.join(root, ".claude", "skills", "grill-me", ".env"), "K=V")
        write(os.path.join(root, ".claude", "settings.json"), "{}")
        os.symlink(os.path.join(root, ".claude"), os.path.join(root, ".claude", "skills", "up"))  # a link never validates
        nas = F.STORAGES["nas"]
        self.assertEqual([e["name"] for e in F.list_dir(nas, ".claude/skills", hidden=True)], ["grill-me"])
        self.assertEqual([e["name"] for e in F.list_dir(nas, ".claude/skills/grill-me", hidden=True)], ["SKILL.md"])
        with self.assertRaises(F.Blocked):  # every request resolves its path first
            F.resolve("nas", ".claude")
        with self.assertRaises(F.WriteBlocked):
            F.make_dir({"s": "nas", "p": ".claude/skills", "name": "new"})
        with self.assertRaises(F.WriteBlocked):
            F.rename({"s": "nas", "p": ".claude/skills/grill-me", "name": "other"})
        write(os.path.join(root, ".claude", "notes.md"), "behind the link")
        with self.assertRaises(FileNotFoundError):  # a name every rule allows: only the link check refuses it
            F.check_no_links(nas, ".claude/skills/up/notes.md", want_dir=False)
        self.assertTrue(os.path.exists(os.path.join(root, ".claude", "skills", "grill-me", "SKILL.md")))
        # .agents can be neither renamed nor trashed (it would take the skills along, out of their rules)
        write(os.path.join(root, ".agents", "skills", "linear", "SKILL.md"), "# linear")
        with self.assertRaises(F.WriteBlocked):
            F.rename({"s": "nas", "p": ".agents", "name": "agents-old"})
        with self.assertRaises(F.WriteBlocked):
            F.resolve_write("nas", ".agents", allow_trash=True)
        self.assertTrue(os.path.exists(os.path.join(root, ".agents", "skills", "linear", "SKILL.md")))

    def test_exposes_blocked_compares_the_target_as_rclone_would(self):
        """Renaming .config to a name only fold() equates (fullwidth dot, ı, ﬁ) lets .config/gh escape the
        copy filter (Go (?i) has no NFKC): refused; a case change keeps the rule and is fine."""
        root = self.tmp.name
        write(os.path.join(root, ".config", "gh", "hosts.yml"), "t")
        nas = F.STORAGES["nas"]
        for name in ["．config", ".confıg", ".conﬁg", "cfg"]:
            self.assertTrue(F.exposes_blocked(nas, ".config", name), name)
        self.assertFalse(F.exposes_blocked(nas, ".config", ".CONFIG"))

    def test_subtree_has_follows_every_twin(self):
        """A source holding a twin folder (here "wındows", one NTFS merges with "Windows") is searched under
        every twin, whichever comes first."""
        root = self.tmp.name
        nas = F.STORAGES["nas"]
        rest = ("windows", "start menu", "programs", "startup")
        for full, decoy in (("Windows", "wındows"), ("wındows", "Windows")):
            base = os.path.join(root, "x" + full)
            os.makedirs(os.path.join(base, "Microsoft", decoy))
            write(os.path.join(base, "Microsoft", full, "Start Menu", "Programs", "Startup", "evil.bat"), "x")
            self.assertTrue(F.subtree_has(nas, "x" + full + "/Microsoft", rest), full)

    def test_subtree_checks_fail_closed_and_are_bounded(self):
        """A listing that fails (timeout, SFTP down) is raised, not taken for an empty folder; a missing one
        is "no"; and a tree of twins is refused after SUBTREE_MAX listings instead of walked."""
        box = F.STORAGES["box"]
        orig = F.rc
        try:
            def down(method, args, timeout=30):
                raise TimeoutError("timed out")
            F.rc = down
            with self.assertRaises(OSError):
                F.forms_write_blocked(box, "x/Library", "Library")
            with self.assertRaises(OSError):
                F.pth_inside(box, "pkgs")
            def missing(method, args, timeout=30):
                raise IOError("directory not found")
            F.rc = missing
            self.assertFalse(F.forms_write_blocked(box, "x/Library", "Library"))
        finally:
            F.rc = orig
        root = self.tmp.name
        nas = F.STORAGES["nas"]
        for twin in ("appdata", "AppData", "APPDATA", "Appdata"):
            os.makedirs(os.path.join(root, "t", twin, "Roaming", "Microsoft"), exist_ok=True)
        orig_max = F.SUBTREE_MAX
        try:
            F.SUBTREE_MAX = 2
            with self.assertRaises(F.Refused):
                F.subtree_has(nas, "t", ("appdata", "roaming", "microsoft", "windows"))
        finally:
            F.SUBTREE_MAX = orig_max

    def test_windows_storages(self):
        """The deployed Windows storages are recognised (flag and drive-letter root), and on them a dotless ı
        is the same letter as i (NTFS upper-cases), so a twin is a clash."""
        for root in ["/C:/Users/demo-user", "/Y:", "C:\\Users\\x"]:
            self.assertTrue(F.is_windows({"root": root}), root)
        self.assertFalse(F.is_windows({"root": "/home/debian"}))
        lines = open(os.path.join(os.path.dirname(os.path.abspath(F.__file__)), "..", "deploy", "filehub.yaml"), encoding="utf-8").read().split("\n")
        i = next(n for n, l in enumerate(lines) if l.strip() == "storages.json: |")
        ind = len(lines[i + 1]) - len(lines[i + 1].lstrip())
        body = []
        for l in lines[i + 1:]:
            if l.strip() and len(l) - len(l.lstrip()) < ind:
                break
            body.append(l[ind:])
        st = {x["id"]: x for x in json.loads("\n".join(body))}
        self.assertEqual(sorted(k for k, v in st.items() if F.is_windows(v)), ["win-station-home", "win-station-y"])
        self.assertEqual(sorted(k for k, v in st.items() if v.get("windows") is True), ["win-station-home", "win-station-y"])
        self.assertEqual(sorted(k for k, v in st.items() if F.is_home(v)),
                         sorted(k for k in st if k.endswith("-home")))
        root = self.tmp.name
        write(os.path.join(root, "w", "file.txt"), "a")
        # NTFS keeps a dotless ı apart from I as well ($UpCase maps U+0131 to itself): no clash there either
        F.STORAGES["nas"]["windows"] = True
        try:
            self.assertEqual(F.clash_entry(F.STORAGES["nas"], "w/fıle.txt"), (None, None))
        finally:
            F.STORAGES["nas"].pop("windows")
        self.assertEqual([k for k, v in st.items() if F.is_pool(v)], ["nas-skills"])

    def test_folders_named_like_blocked_files_can_be_opened(self):
        root = self.tmp.name
        write(os.path.join(root, "fn", "kubeconfig-templates", "AAPL.csv"), "1")
        write(os.path.join(root, "fn", ".env", "lib", "site.py"), "x")
        write(os.path.join(root, "fn", "secret.env"), "x")
        nas = F.STORAGES["nas"]
        write(os.path.join(root, "fn", "id_rsa"), "k")
        write(os.path.join(root, "fn", "plain", ".env"), "TOKEN=1")
        names = [e["name"] for e in F.list_dir(nas, "fn", True)]
        self.assertEqual(sorted(names), ["kubeconfig-templates", "plain"])
        self.assertEqual(F.resolve("nas", "fn/kubeconfig-templates")[1], "fn/kubeconfig-templates")
        # existing files and the .env folder: still refused (only a folder passes the kind check)
        for p in ["fn/secret.env", "fn/gone.env", "fn/kubeconfig-templates/.env", "fn/.env", "fn/id_rsa", "fn/plain/.env"]:
            with self.assertRaises(F.Blocked, msg=p):
                F.resolve("nas", p)
        batch = F.trash_batch()
        F.move_to_trash(nas, "fn/plain", batch)
        self.assertFalse(os.path.exists(os.path.join(root, "fn", "plain")))

    def test_names_are_judged_as_what_they_will_be(self):
        """mkdir says the kind it means: a folder named for credentials cannot be made (it would vanish), nor
        one named like a history file. A missing protected name is Hidden (the same 403 and audit row)."""
        F.STORAGES["nas"]["readonly"] = False
        os.makedirs(os.path.join(self.tmp.name, "q"))
        os.makedirs(os.path.join(self.tmp.name, "q", "chat"))
        self.assertEqual(F.resolve("nas", "q/chat")[1], "q/chat")
        for name in ["kubeconfigs", ".envs", ".directory_history", "fish_history"]:
            with self.assertRaises(F.Blocked, msg=name):
                F.make_dir({"s": "nas", "p": "q", "name": name})
        with self.assertRaises(F.Hidden):
            F.resolve("nas", "q/gone.env")
        write(os.path.join(self.tmp.name, "q", "real.env"), "x")
        with self.assertRaises(F.Blocked) as cm:
            F.resolve("nas", "q/real.env")
        self.assertNotIsInstance(cm.exception, F.Hidden)
        # a skill folder kept in the trash does not move out whole (its state files would show elsewhere)
        write(os.path.join(self.tmp.name, ".trash", "b2", "proj", ".agents", "skills", "nb", "SKILL.md"), "x")
        with self.assertRaises(F.WriteBlocked):
            F.resolve_write("nas", ".trash/b2/proj/.agents/skills/nb", allow_trash=True)
        self.assertEqual(F.resolve_write("nas", ".trash/b2/proj", allow_trash=True)[1], ".trash/b2/proj")

    def test_filter_rules_never_cross_a_slash_and_are_all_there(self):
        for flt in [F.rclone_filter(), F.rclone_filter(skill=True, plain_levels=2), F.rclone_filter(windows=True, src="a/b")]:
            for rule in flt["FilterRule"]:
                body = re.sub(r"\[[^\]]*\]", "", re.sub(r"\\.", "", rule))
                self.assertIsNone(re.search(r"\.[+*?]", body), rule)  # rx() turns only ".*" into "[^/]*"
        rules = "\n".join(F.rclone_filter()["FilterRule"])
        for r in [F.BLOCKED_FOLDER_NAMES, F.BLOCKED_FILE_FOLDERS]:
            self.assertIn(r.pattern.removeprefix("^").removesuffix("$").replace(".*", "[^/]*")[:40], rules)
        folder_rules = [r for r in F.rclone_filter()["FilterRule"] if "\\.homelab" in r and r.endswith("}}/**")]
        self.assertEqual(len(folder_rules), 1)  # the folder rule itself (the file rule starts the same way)
        self.assertIn("|[^/]*_history|", folder_rules[0])
        self.assertIn("+ /{{[^/]*}}/{{[^/]*}}", F.rclone_filter(skill=True, plain_levels=2)["FilterRule"])
        one = F.rclone_filter(skill=True, plain_levels=1)["FilterRule"]
        self.assertIn("+ /{{[^/]*}}", one)
        self.assertNotIn("+ /{{[^/]*}}/{{[^/]*}}", one)
        self.assertIn(F.KEY_FILES.pattern.removeprefix("^").removesuffix("$").replace(".*", "[^/]*")[:30],
                      "\n".join(F.rclone_filter()["FilterRule"]))
        self.assertIn("\\x{fffd}", "\n".join(F.rclone_filter()["FilterRule"]))
        # .agents and claude-config: left out only of copies into storages that run agents
        host = [re.compile(r[len("- {{"):-len("}}/**")]) for r in F.rclone_filter()["FilterRule"] if r.endswith("}}/**") and "\\x{" not in r]
        nas_dirs = [re.compile(r[len("- {{"):-len("}}/**")]) for r in F.rclone_filter(agents=False)["FilterRule"] if r.endswith("}}/**") and "\\x{" not in r]
        for n in ["claude-config", ".agents", "agent-skills", ".agents.bak", "Claude-Config (1)", "copy of agent-skills", "agent-skills 2."]:
            self.assertTrue(any(d.fullmatch(n) for d in host), n)  # with their copies (write_blocked)
            self.assertFalse(any(d.fullmatch(n) for d in nas_dirs), n)
        self.assertFalse(any(d.fullmatch("claude-config.zip") for d in host))  # as write_blocked: not an archive's name
        for n in [".cache/agent-skills", ".cache/agent-skills.bak", ".Cache/Agent-Skills (1)"]:  # the vendor cache stays off the NAS
            self.assertTrue(any(d.fullmatch(n) for d in nas_dirs), n)
        self.assertTrue(F.write_blocked(".agents/x"))  # everywhere: renamed on the NAS, a skill folder would show its state
        nas = F.rclone_filter(agents=False)["FilterRule"]
        self.assertIn("- {{(?i)library/launchagents}}/**", nas)  # only the agent folders go along
        sk = [re.compile(r[len("- {{"):-len("}}")]) for r in nas if r.startswith("- {{(?i)((copy of )?\\.agents") and r.endswith("[^/]*}}")]
        self.assertEqual(len(sk), 1)  # and their state does not, copies included
        for n in [".agents/skills/x/state.json", "agent-skills.bak/vendor/v/a/b.db", "Claude-Config (1)/Skills 2/x/s.json",
                  "agent-skills/skills/x/state.json", "Copy of .agents/skills/x/y"]:
            self.assertTrue(sk[0].fullmatch(n), n)
        for n in ["notes/skills/x/state.json", ".claude.bak/skills/x/state.json", "agent-skills.wt-x/skills/x/state.json",
                  "agent-skills.zip/skills/x/state.json"]:
            self.assertFalse(sk[0].fullmatch(n), n)
        cache = F.rclone_filter(src="home/.cache", agents=False)["FilterRule"]  # rule 0: the vendor cache's copies too
        root = [re.compile(r[len("- /{{"):-len("}}/**")]) for r in cache if r.startswith("- /{{(?i)(copy of )?(agent-skills)") and r.endswith("/**")]
        self.assertEqual(len(root), 1)
        for n in ["agent-skills", "agent-skills.bak", "Agent-Skills (1)"]:
            self.assertTrue(root[0].fullmatch(n), n)
        one = F.rclone_filter(skill=True, plain_levels=1)["FilterRule"]
        self.assertEqual(sum(1 for r in one if r.startswith("+ /") and "tokeniz" in r), 1)
        self.assertFalse(any(r.startswith("+ /{{[^/]*}}/{{(?i)(tokeniz") for r in one))
        base = F.blocklist_fingerprint()
        for name, val in [("KEY_FILES", re.compile("x")), ("SKILL_DOC", ("md",)), ("SKILL_NAMES", re.compile("x"))]:
            old = getattr(F, name)
            setattr(F, name, val)
            try:
                self.assertNotEqual(F.blocklist_fingerprint(), base, name)
            finally:
                setattr(F, name, old)
        self.assertEqual(F.glob_literal("a{b}[c]*?\\d"), "a\\{b\\}\\[c\\]\\*\\?\\\\d")

    def test_name_rules_take_linear_time(self):
        """No rule may backtrack exponentially: blocked() runs on every listed name, holding the GIL. Names
        longer than a disk allows are hidden before any rule runs (a request can carry 60k characters)."""
        for n in ["Cookie" + "_Part" * 60 + ".mp4", "notes/cookies" + "-a" * 120, "x" + "_cookie" * 35 + ".mp4",
                  "id_rsa" + "-a" * 120, "a" + "_kubeconfig" * 22 + ".mp4", "tok" + "en_" * 80 + ".mp4", "cookie." * 36 + "!",
                  "cookie." * 9000 + "!", "\ufdfa" * 255]:
            t = time.monotonic()
            for d in (False, True, None):
                F.blocked(n, d)
            self.assertLess(time.monotonic() - t, 0.05, n)

    def test_write_targets_hidden_as_the_other_kind_are_refused(self):
        """Whether or not a hidden entry of the other kind is there, the answer is the same."""
        F.STORAGES["nas"]["readonly"] = False
        write(os.path.join(self.tmp.name, "f", "fish_history"), "h")
        os.makedirs(os.path.join(self.tmp.name, "f", "kubeconfigs"))
        os.makedirs(os.path.join(self.tmp.name, "g"))
        for parent in ("f", "g"):
            with self.assertRaises(F.Blocked, msg=parent):
                F.make_dir({"s": "nas", "p": parent, "name": "fish_history"})
            with self.assertRaises(F.Blocked, msg=parent):
                F.upload_check(F.STORAGES["nas"], parent + "/kubeconfigs", False)
        write(os.path.join(self.tmp.name, "g", "notes.txt"), "x")
        with self.assertRaises(F.Blocked):
            F.rename({"s": "nas", "p": "g/notes.txt", "name": "kubeconfigs"})
        os.makedirs(os.path.join(self.tmp.name, "g", "sub"))
        with self.assertRaises(F.Blocked):
            F.rename({"s": "nas", "p": "g/sub", "name": "fish_history"})
        with self.assertRaises(F.Blocked):
            F.rename({"s": "nas", "p": "g/sub", "name": "price_history2"})
        # folders named by KEY_FILES too: a hidden key file of that name would answer (Fable 2026-12-10)
        for n in ["kubeconfig-templates", "github_id_rsa"]:
            with self.assertRaises(F.Blocked):
                F.make_dir({"s": "nas", "p": "g", "name": n})
        # a case-only rename keeps the name it has
        os.makedirs(os.path.join(self.tmp.name, "g", "prices"))
        self.assertEqual(F.rename({"s": "nas", "p": "g/prices", "name": "Prices"})[2], "g/Prices")
        # a hidden source folder is missing before the new name is judged: 404 whether it is there or not
        os.makedirs(os.path.join(self.tmp.name, "n", "secrets.md"))
        os.makedirs(os.path.join(self.tmp.name, "m"))
        for parent in ("n", "m"):
            with self.assertRaises(FileNotFoundError, msg=parent):
                F.rename({"s": "nas", "p": parent + "/secrets.md", "name": "tokens"})

    def test_lookups_do_not_pass_a_link(self):
        """resolve() finds a protected name's kind without following a link partway along."""
        os.makedirs(os.path.join(self.tmp.name, "outside", "fish_history"))
        os.symlink(os.path.join(self.tmp.name, "outside"), os.path.join(self.tmp.name, "lnk"))
        with self.assertRaises(F.Hidden):
            F.resolve("nas", "lnk/fish_history")

    def test_a_link_answers_as_missing_wherever_it_is(self):
        """A link, or a path through one, is missing for copies, whatever is behind it (code-review 2026-12-10)."""
        F.STORAGES["nas"]["readonly"] = False
        os.makedirs(os.path.join(self.tmp.name, "outside", "env.d"))
        os.makedirs(os.path.join(self.tmp.name, "outside", "dirx"))
        write(os.path.join(self.tmp.name, "outside", "f.md"), "x")
        os.symlink(os.path.join(self.tmp.name, "outside"), os.path.join(self.tmp.name, "lnk"))
        os.makedirs(os.path.join(self.tmp.name, "c"))
        os.symlink(os.path.join(self.tmp.name, "outside", "env.d"), os.path.join(self.tmp.name, "c", "env.d"))
        os.makedirs(os.path.join(self.tmp.name, "d", "env.d"))
        os.makedirs(os.path.join(self.tmp.name, "out"))
        nas = F.STORAGES["nas"]
        for p in ["lnk/f.md", "lnk/dirx", "c/env.d", "lnk/none"]:
            self.assertIsNone(F.kind_unlinked(nas, p), p)
        self.assertEqual(F.kind_unlinked(nas, "d/env.d"), "dir")
        for p in ["c/env.d", "d/env.d", "e/env.d", "lnk/env.d"]:  # a link, a folder, nothing, through a link: one answer
            with self.assertRaises(F.Blocked, msg=p):  # Hidden among them: answered and audited the same
                F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": p}], "dst": {"s": "nas", "p": "out"}})
        for p in ["lnk/f.md", "lnk/dirx", "lnk/none"]:
            with self.assertRaises(FileNotFoundError, msg=p):
                F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": p}], "dst": {"s": "nas", "p": "out"}})

    def test_merge_targets_are_checked_for_links_at_every_level(self):
        nas = F.STORAGES["nas"]
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(os.path.join(self.tmp.name, "t", "m", "sub", "deep"))
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.tmp.name, "t", "m", "l"))
        os.symlink(outside, os.path.join(self.tmp.name, "t", "m", "sub", "l2"))
        os.mkfifo(os.path.join(self.tmp.name, "t", "m", "sub", "fifo"))
        into, cache = (nas, "t"), {}
        for p in ["m/l", "m/L", "m/sub/l2", "m/sub/fifo"]:
            self.assertTrue(F.lands_on_link(into, p, cache), p)
        for p in ["m/sub/deep", "m/new", "m/new/x", "m/sub/deep/x"]:
            self.assertFalse(F.lands_on_link(into, p, cache), p)
        box = {"id": "box", "type": "sftp", "root": "/x"}
        old = F.real_entries, F.sftp_links
        calls = []

        def down(s, rel, fresh=False):
            calls.append(rel)
            raise IOError("timed out")
        F.real_entries = down
        try:  # a listing that fails: once per folder, every entry left out
            cache = {}
            self.assertTrue(all(F.lands_on_link((box, "t"), f"m/x{i}", cache) for i in range(50)))
            self.assertEqual(calls, ["t/m"])
            F.real_entries, F.sftp_links = (lambda s, rel, fresh=False: {"a": True}), (lambda s, rel: ["conf"])
            self.assertTrue(F.lands_on_link((box, "t"), "m/conf", {}))  # over SFTP the links come from sftp_links
            self.assertTrue(F.lands_on_link((box, "t"), "m/Conf", {}))  # one name where case may fold
            box["case_sensitive"] = True
            self.assertFalse(F.lands_on_link((box, "t"), "m/Conf", {}))  # two names on ext4
        finally:
            F.real_entries, F.sftp_links = old

    def test_an_entry_gone_while_listing_does_not_hide_a_link(self):
        os.makedirs(os.path.join(self.tmp.name, "t", "m"))
        os.symlink(self.tmp.name, os.path.join(self.tmp.name, "t", "m", "conf"))
        write(os.path.join(self.tmp.name, "t", "m", "tmp~"), "x")
        real = os.lstat

        def flaky(path, *a, **k):
            if path.endswith("tmp~"):
                raise FileNotFoundError(path)  # removed between listdir and lstat
            return real(path, *a, **k)
        F.os.lstat = flaky
        try:
            self.assertTrue(F.lands_on_link((F.STORAGES["nas"], "t"), "m/conf", {}))
        finally:
            F.os.lstat = real

    def test_a_case_only_rename_is_judged_where_the_disk_tells_case(self):
        nas = F.STORAGES["nas"]
        nas.update(readonly=False, case_sensitive=True)
        write(os.path.join(self.tmp.name, "r", "Env.d"), "x")
        with self.assertRaises(F.Blocked):  # on ext4 "env.d" is another name: judged like any other
            F.rename({"s": "nas", "p": "r/Env.d", "name": "env.d"})
        os.makedirs(os.path.join(self.tmp.name, "r", "sshKeys"))  # hidden (camelCase)
        write(os.path.join(self.tmp.name, "r", "Report", "a.md"), "x")
        self.assertFalse(F.lands_on_hidden((nas, "r"), "sshkeys", {}))  # a twin is another entry there
        self.assertIsNone(F.clash_entry(nas, "r/report")[0])  # ... and so is "report" beside "Report"
        F.make_dir({"s": "nas", "p": "", "name": ".Trash"})  # an ordinary folder there, not the trash
        F.make_dir({"s": "nas", "p": ".Trash", "name": "x"})
        nas.pop("case_sensitive")
        self.assertTrue(F.lands_on_hidden((nas, "r"), "sshkeys", {}))
        self.assertEqual(F.clash_entry(nas, "r/report"), ("dir", "Report"))
        with self.assertRaises(F.Refused):  # where the disk folds case, ".Trash" is the trash
            F.make_dir({"s": "nas", "p": ".Trash", "name": "y"})

    def test_copies_of_credential_folders_are_not_exposed_by_a_rename(self):
        nas = F.STORAGES["nas"]
        nas["readonly"] = False
        write(os.path.join(self.tmp.name, "home", ".config", "gh", "hosts.yml"), "t")
        for name in [".config (\uff08conflicted copy)", ".config (\u2474 conflicted copy)", "config"]:
            with self.assertRaises(F.Refused, msg=name):  # read either way, the new name must keep .config
                F.rename({"s": "nas", "p": "home/.config", "name": name})
        F.rename({"s": "nas", "p": "home/.config", "name": ".config.bak"})  # a copy's name keeps it hidden
        self.assertTrue(F.blocked("home/.config.bak/gh/hosts.yml"))
        self.assertIsNone(F.TRASH_BATCH.match("20200101-000000-abcdef\n"))
        self.assertIsNone(F.TRASH_BATCH.match("2020010\uff11-000000-abcdef"))
        write(os.path.join(self.tmp.name, "backup", ".config", "gh (1)", "hosts.yml"), "t")
        write(os.path.join(self.tmp.name, "backup", ".config", "nvim", "init.lua"), "x")
        write(os.path.join(self.tmp.name, "backup", ".config.bak", "gh", "hosts.yml"), "t")
        self.assertTrue(F.blocked("backup/.config/gh (1)/hosts.yml"))
        for p in ["backup/.config", "backup/.config.bak"]:
            with self.assertRaises(F.Refused, msg=p):  # cfg/gh would show the token
                F.rename({"s": "nas", "p": p, "name": "config-old"})

    def test_history_names_are_hidden_alike_for_files_and_folders(self):
        nas = F.STORAGES["nas"]
        nas["readonly"] = False
        write(os.path.join(self.tmp.name, "src", "price_history", "a.md"), "x")
        got = []
        for there in (False, True):
            dst = f"fish{int(there)}"
            os.makedirs(os.path.join(self.tmp.name, dst))
            if there:
                write(os.path.join(self.tmp.name, dst, "price_history"), "data")
            with self.assertRaises(F.Blocked) as c:  # the folder is hidden itself: the same answer either way
                F._plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "src/price_history"}], "dst": {"s": "nas", "p": dst}})
            got.append(type(c.exception))
        self.assertEqual(got[0], got[1])
        with self.assertRaises(F.Blocked):  # "env.d" with an ideographic space: hidden as a folder, refused by name
            F.check_target(nas, "x/env.d\u3000", False)
        self.assertTrue(F.name_only("x/env.d\u3000", False))

    def test_merge_checks_list_each_target_folder_once(self):
        nas = F.STORAGES["nas"]
        os.makedirs(os.path.join(self.tmp.name, "lk"))
        os.symlink(self.tmp.name, os.path.join(self.tmp.name, "lk", "Conf"))
        self.assertTrue(F.lands_on_link((nas, "lk"), "conf", {}))  # a twin of a link, where the disk folds case
        names = [f"f{i:05d}.md" for i in range(5000)]
        os.makedirs(os.path.join(self.tmp.name, "big"))
        for n in names:
            open(os.path.join(self.tmp.name, "big", n), "w").close()
        cache, seen = {}, {}
        t0 = time.monotonic()
        for n in names:
            self.assertFalse(F.lands_on_link((nas, "big"), n, cache))
            self.assertFalse(F.lands_on_hidden((nas, "big"), "x" + n, seen))
        self.assertLess(time.monotonic() - t0, 2)  # one key set a folder: was O(source x target)

    def test_purge_skips_odd_dates_and_busy_batches(self):
        nas = F.STORAGES["nas"]
        nas["readonly"] = False
        for b in ["20261301-000000-abcdef", "20200101-000000-abcdef", "20200102-000000-abcdef", "2020010１-000000-abcdef"]:
            write(os.path.join(self.tmp.name, ".trash", b, "x"), "x")
        F.JOBS[993] = {"id": 993, "op": "move", "state": "queued",
                       "spec": {"src": {"s": "nas", "p": ".trash/20200102-000000-abcdef/x"}, "dst": {"s": "nas", "p": ""}}}
        try:
            gone = F.purge_trash()
        finally:
            F.JOBS.pop(993, None)
        self.assertEqual(gone, [("nas", "20200101-000000-abcdef")])  # not the busy one; the odd names are not ours
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp.name, ".trash"))),
                         sorted(["20261301-000000-abcdef", "20200102-000000-abcdef", "2020010１-000000-abcdef"]))

    def test_sftp_trash_check_follows_no_root_link(self):
        """Over SFTP the trash is judged by its own name: a links-skipped root listing, then .trash itself (code-review)."""
        sf = {"id": "sf", "type": "sftp", "root": "/x"}
        old = F.real_entries, F.listing_or_none
        try:
            for root, there, ok in [({"docs": True}, None, True), ({"docs": True}, ["a"], False), ({".Trash": True}, None, True),
                                    ({".trash": False}, None, False)]:
                F.TRASH_CHECKED.clear()
                F.real_entries = lambda s, rel, fresh=False, root=root: root
                F.listing_or_none = lambda s, rel, dirs_only, there=there: there
                if ok:
                    F.check_trash_folder(sf, "b")
                else:
                    with self.assertRaises(F.Refused, msg=repr(root)):
                        F.check_trash_folder(sf, "b")
        finally:
            F.real_entries, F.listing_or_none = old
            F.TRASH_CHECKED.clear()

    def test_trash_spellings_and_links(self):
        nas = F.STORAGES["nas"]
        F.STORAGES["nas"]["readonly"] = False
        self.assertTrue(F.in_trash(".Trash/x", nas))
        self.assertFalse(F.in_trash(".Trash/x", dict(nas, case_sensitive=True)))  # someone's own folder on ext4
        os.makedirs(os.path.join(self.tmp.name, ".trash"))
        for p in [".trash", ".Trash", "\uff0etrash"]:  # the trash itself never moves
            with self.assertRaises(F.Refused, msg=p):
                F.resolve_write("nas", p, allow_trash=True)
        os.rmdir(os.path.join(self.tmp.name, ".trash"))
        outside = os.path.join(self.tmp.name, "..", os.path.basename(self.tmp.name) + "-outside")
        os.makedirs(outside)
        try:
            os.symlink(outside, os.path.join(self.tmp.name, ".trash"))
            write(os.path.join(self.tmp.name, "doc.md"), "x")
            with self.assertRaises(F.Refused):
                F.move_to_trash(nas, "doc.md", F.trash_batch())
            self.assertEqual(os.listdir(outside), [])
        finally:
            shutil.rmtree(outside)

    def test_renames_and_deletes_hold_their_paths(self):
        F.STORAGES["nas"]["readonly"] = False
        os.makedirs(os.path.join(self.tmp.name, "dst", "bar"))
        write(os.path.join(self.tmp.name, "proj", "a.md"), "x")
        F.JOBS[991] = {"id": 991, "op": "copy", "state": "queued", "spec": {"src": {"s": "nas", "p": "x/foo"}, "dst": {"s": "nas", "p": "dst"}}}
        try:
            with self.assertRaises(F.Refused):  # renamed into a queued job's target
                F.rename({"s": "nas", "p": "dst/bar", "name": "foo"})
            with self.assertRaises(F.Refused):  # a folder made inside it
                F.make_dir({"s": "nas", "p": "dst", "name": "foo"})
            with F.holding([(F.STORAGES["nas"], "proj")]):  # a rename or delete in progress
                with self.assertRaises(F.Refused):
                    F.plan_transfer("t", {"op": "move", "items": [{"s": "nas", "p": "proj"}], "dst": {"s": "nas", "p": "dst"}})
            self.assertEqual(F.HELD, {})
        finally:
            F.JOBS.clear()

    def test_a_count_that_misses_a_folder_is_a_lower_bound(self):
        for n in ["t/a/x.md", "t/a/.env", "t/b/y.md", "t/.env"]:
            write(os.path.join(self.tmp.name, n), "x")
        old = F.kept_entries, F.rc, F.save_job

        def rc(method, args, timeout=None):
            path = os.path.join(args["fs"], args["remote"])
            if path.endswith("/t/a"):
                raise IOError("connection lost")
            return {"list": [{"Path": n, "IsDir": os.path.isdir(os.path.join(path, n))} for n in os.listdir(path)]}
        F.kept_entries = lambda job, s, rel, flt: iter([("a", True), ("a/x.md", False), ("b", True), ("b/y.md", False)])
        F.rc, F.save_job = rc, lambda job: None
        try:
            _, n, at_least = F.tighten_filter({"id": 0}, F.STORAGES["nas"], "t", {"FilterRule": []})
            self.assertEqual((n, at_least), (1, True))  # t/.env counted, t/a/.env not: "at least 1"
        finally:
            F.kept_entries, F.rc, F.save_job = old

    def test_listing_errors_name_the_folders_rclone_may_not_open(self):
        dirs = {"a", "a: b", "ok"}

        def line(obj, msg, level="error", kind="string"):
            return json.dumps({"level": level, "msg": msg, "object": obj, "objectType": kind})
        good = line("a: b", 'failed to open directory "a: b": open /x/t/a: b: permission denied')
        self.assertEqual(F.denied_folders(good, dirs), {"a: b"})  # not "a" (the text log could not tell)
        nel = json.dumps({"level": "error", "msg": "failed to open directory: permission denied", "object": "data\u0085old",
                          "objectType": "string"}, ensure_ascii=False)  # rclone writes U+0085 raw
        self.assertEqual(F.denied_folders(nel, {"data\u0085old"}), {"data\u0085old"})
        quoted = line("ok", 'error listing: sftp: "Permission Denied" (SSH_FX_PERMISSION_DENIED)')
        self.assertIsNone(F.denied_folders(quoted, dirs))  # the quoted words alone do not count
        for bad in [line("a", "error listing: connection lost"), line("gone", "permission denied"),
                    line("", "permission denied"), line("a", "permission denied", level="warning"),
                    line("a", "permission denied", kind="*local.Object"), "panic: boom", "",
                    good + "\n" + line("a", "error listing: connection lost"),  # one good line does not excuse another
                    good + "\npanic: boom"]:
            self.assertIsNone(F.denied_folders(bad, dirs), bad)

    def test_counting_is_cancelled_at_once_and_unreadable_folders_are_left_out(self):
        stub = os.path.join(self.tmp.name, "rclone-stub")
        old = F.RCLONE
        F.RCLONE = stub
        job = {"id": 4242}
        try:
            with open(stub, "w") as fh:
                fh.write("#!/bin/sh\nexec sleep 30\n")  # one process, as rclone is
            os.chmod(stub, 0o755)
            F.CANCEL.add(4242)
            t = time.monotonic()
            with self.assertRaises(F.Cancelled):
                list(F.kept_entries(job, F.STORAGES["nas"], "", {"FilterRule": []}))
            self.assertLess(time.monotonic() - t, 5)  # rclone printed nothing; the cancel still stopped it
            F.CANCEL.discard(4242)
            err = os.path.join(self.tmp.name, "stub-err")
            out = os.path.join(self.tmp.name, "stub-out")
            with open(out, "w") as fh:
                fh.write('[\n{"Path":"locked","IsDir":true},\n{"Path":"ok","IsDir":true},\n{"Path":"ok/a.txt","IsDir":false}\n]\n')
            with open(stub, "w") as fh:
                fh.write(f"#!/bin/sh\ncat '{out}'\ncat '{err}' >&2\nexit 6\n")
            with open(err, "w") as fh:
                fh.write(json.dumps({"level": "error", "object": "locked", "objectType": "string",
                                     "msg": 'failed to open directory "locked": open /t/locked: permission denied'}) + "\n")
            got = list(F.kept_entries(job, F.STORAGES["nas"], "", {"FilterRule": []}))
            self.assertEqual(got, [("locked", True), ("ok", True), ("ok/a.txt", False), ("locked", None)])
            F.save_job = lambda j: None
            flt, n, at_least = F.tighten_filter({"id": 4242, "phase": None}, F.STORAGES["nas"], "", {"FilterRule": ["+ x"]})
            self.assertEqual(flt["FilterRule"][:2], ["- /locked/**", "- /locked"])
            old_dirs, F.LEFT_OUT_DIRS = F.LEFT_OUT_DIRS, 0  # no full count: what it excluded itself, as a lower bound
            try:
                self.assertEqual(F.tighten_filter({"id": 4242, "phase": None}, F.STORAGES["nas"], "", {"FilterRule": []})[1:], (1, True))
            finally:
                F.LEFT_OUT_DIRS = old_dirs
            self.assertEqual(F.left_out_note({"op": "copy", "left_out": 1, "left_out_min": True})[:6], "至少 1 项")
            with open(err, "w") as fh:  # an error that is not a refusal: the job fails, nothing is skipped quietly
                fh.write(json.dumps({"level": "error", "object": "ok", "objectType": "string", "msg": "error listing: i/o timeout"}) + "\n")
            with self.assertRaises(IOError):
                list(F.kept_entries(job, F.STORAGES["nas"], "", {"FilterRule": []}))
        finally:
            F.RCLONE = old
            F.CANCEL.discard(4242)
            F.save_job = SAVE_JOB

    def test_a_merge_does_not_write_into_a_protected_twin(self):
        os.makedirs(os.path.join(self.tmp.name, "dst", "x", "sshKeys"))
        os.makedirs(os.path.join(self.tmp.name, "dst", "x", "notes"))
        into = (F.STORAGES["nas"], "dst")
        seen = {}
        self.assertTrue(F.lands_on_hidden(into, "x/sshkeys", seen))
        self.assertTrue(F.lands_on_hidden(into, "x/SSHKEYS", seen))  # by disk_key, not as spelled
        self.assertFalse(F.lands_on_hidden(into, "x/sshKeys2", seen))
        self.assertFalse(F.lands_on_hidden(into, "x/notes", seen))
        self.assertFalse(F.lands_on_hidden(into, "y/sshkeys", seen))  # nothing there
        write(os.path.join(self.tmp.name, "dst", "x", "sshKeys_history"), "h")  # hidden as a file only
        self.assertTrue(F.lands_on_hidden(into, "x/sshkeys_history", {}))
        old = F.listing_or_none

        def down(*a, **k):
            raise IOError("sftp down")
        F.listing_or_none = down
        try:
            self.assertTrue(F.lands_on_hidden(into, "x/apikeys", {}))  # the target cannot tell: left out
        finally:
            F.listing_or_none = old

    def test_audit_keeps_names_that_are_not_utf8(self):
        F.open_db(os.path.join(self.tmp.name, "state", "fh.db"))
        try:
            F.audit("t", "trash", "nas", "x\udc80y", "refused")
            self.assertEqual(F.audit_view()[0]["path"], "x\\udc80y")
        finally:
            F.DB.close()
            F.DB = None

    def test_renames_and_restarts(self):
        F.STORAGES["nas"]["readonly"] = False
        write(os.path.join(self.tmp.name, "q", "notes.txt"), "x")
        with self.assertRaises(F.Blocked):  # a file renamed to a name it would vanish under
            F.rename({"s": "nas", "p": "q/notes.txt", "name": "zsh_history"})
        F.open_db(os.path.join(self.tmp.name, "state", "fh.db"))
        try:
            F.DB.execute("INSERT INTO jobs(created,user,op,spec,state,phase,bytes,total) VALUES(CAST(strftime('%s','now') AS INTEGER),'t','copy',?,'running','count',0,0)",
                         (json.dumps({"src": {"s": "nas", "p": "q"}, "dst": {"s": "nas", "p": "r"}, "dir": True}),))
            F.JOBS.clear()
            F.load_jobs()
            [job] = F.JOBS.values()
            self.assertEqual(job["state"], "queued")  # a deploy during the listing: once more
            F.DB.execute("UPDATE jobs SET state='running', phase='count'")
            F.JOBS.clear()
            F.load_jobs()
            [job] = F.JOBS.values()
            self.assertEqual(job["state"], "failed")  # twice: the listing may be what restarts us
            self.assertTrue(job["finished"])
            self.assertNotIn("目标里", job["error"])  # nothing copied: no claim about a partial copy
            self.assertEqual((F.audit_view()[0]["action"], F.audit_view()[0]["result"]), ("copy", "failed"))
        finally:
            F.JOBS.clear()
            while not F.QUEUE.empty():
                F.QUEUE.get_nowait()
            F.DB.close()
            F.DB = None

    def test_the_busy_check_is_made_again_with_the_lock(self):
        """Two plans for one target listing folders at once: the second to take the lock is refused."""
        F.STORAGES["nas"]["readonly"] = False
        write(os.path.join(self.tmp.name, "src", "a.md"), "x")
        os.makedirs(os.path.join(self.tmp.name, "out"))
        F.open_db(os.path.join(self.tmp.name, "state", "fh.db"))
        orig = F._plan_transfer

        def slow(user, body):  # another plan queues the same target while this one lists folders
            got = orig(user, body)
            F.JOBS[999] = {"id": 999, "state": "queued", "spec": {"src": {"s": "nas", "p": "x/src"}, "dst": {"s": "nas", "p": "out"}}}
            return got
        F._plan_transfer = slow
        try:
            with self.assertRaises(F.Refused) as e:
                F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "src"}], "dst": {"s": "nas", "p": "out"}})
            self.assertEqual(e.exception.item, ("nas", "src"))
            self.assertEqual(list(F.JOBS), [999])  # nothing queued
        finally:
            F._plan_transfer = orig
            F.JOBS.clear()
            while not F.QUEUE.empty():
                F.QUEUE.get_nowait()
            F.DB.close()
            F.DB = None

    def test_old_and_cancelled_rows_are_not_resumed(self):
        F.open_db(os.path.join(self.tmp.name, "state", "fh2.db"))
        try:
            spec = {"src": {"s": "nas", "p": "q"}, "dst": {"s": "nas", "p": "r"}, "dir": True}
            F.DB.execute("INSERT INTO jobs(id,created,user,op,spec,state,bytes,total) VALUES(1,1,'t','move',?,'queued',0,0)", (json.dumps(spec),))
            F.DB.execute("INSERT INTO jobs(id,created,user,op,spec,state,bytes,total) VALUES(2,CAST(strftime('%s','now') AS INTEGER),'t','move',?,'running',0,0)",
                         (json.dumps({**spec, "cancel": 1}),))
            F.JOBS.clear()
            q, F.QUEUE = F.QUEUE, queue.Queue()
            try:
                F.load_jobs()
                self.assertEqual(list(F.QUEUE.queue), [])  # neither runs
            finally:
                F.QUEUE = q
            self.assertEqual((F.JOBS[1]["state"], F.JOBS[2]["state"]), ("failed", "cancelled"))
        finally:
            F.DB.close()
            F.DB = None
            F.JOBS.clear()

    def test_jobs_load_once_the_database_answers(self):
        F.open_db(os.path.join(self.tmp.name, "state", "fh3.db"))
        try:
            now = int(time.time())
            spec = json.dumps({"src": {"s": "nas", "p": "q"}, "dst": {"s": "nas", "p": "r"}, "dir": True})
            F.DB.execute("INSERT INTO jobs(id,created,user,op,spec,state,bytes,total) VALUES(7,?,'t','copy',?,'queued',0,0)", (now, spec))
            F.DB.execute("INSERT INTO jobs(id,created,user,op,spec,state,bytes,total) VALUES(8,?,'t','copy',?,'queued',0,0)", (now, spec))
            F.JOBS.clear()
            F.JOBS[8] = {"id": 8, "state": "running", "spec": json.loads(spec)}  # made after the failed start, running
            q, F.QUEUE = F.QUEUE, queue.Queue()
            try:
                F.load_jobs()
                self.assertEqual(list(F.QUEUE.queue), [7])  # 8 is not queued a second time
            finally:
                F.QUEUE = q
            self.assertEqual(F.JOBS[8]["state"], "running")
            self.assertTrue(F.JOBS_LOADED[0])
        finally:
            F.DB.close()
            F.DB = None
            F.JOBS.clear()

    def test_unfinished_jobs_are_loaded_however_many_came_after(self):
        F.open_db(os.path.join(self.tmp.name, "state", "fh.db"))
        try:
            spec = json.dumps({"src": {"s": "nas", "p": "q"}, "dst": {"s": "nas", "p": "r"}, "dir": True})
            F.DB.execute("INSERT INTO jobs(created,user,op,spec,state,bytes,total) VALUES(CAST(strftime('%s','now') AS INTEGER),'t','copy',?,'queued',0,0)", (spec,))
            for _ in range(60):
                F.DB.execute("INSERT INTO jobs(created,user,op,spec,state,bytes,total) VALUES(CAST(strftime('%s','now') AS INTEGER),'t','copy',?,'done',0,0)", (spec,))
            F.DB.execute("INSERT INTO jobs(created,user,op,spec,state,phase,bytes,total) VALUES(CAST(strftime('%s','now') AS INTEGER),'t','copy',?,'running','count',0,0)", (spec,))
            F.JOBS.clear()
            F.load_jobs()
            self.assertEqual(F.JOBS[1]["state"], "queued")
            self.assertEqual(F.DB.execute("SELECT state FROM jobs WHERE id=62").fetchone()[0], "queued")
            F.JOBS.clear()
            F.load_jobs()  # a second restart before a worker took it: still queued, not failed
            self.assertEqual(F.JOBS[62]["state"], "queued")
            self.assertEqual(json.loads(F.DB.execute("SELECT spec FROM jobs WHERE id=62").fetchone()[0])["count_restarts"], 1)
        finally:
            F.JOBS.clear()
            while not F.QUEUE.empty():
                F.QUEUE.get_nowait()
            F.DB.close()
            F.DB = None

    def test_one_job_per_target_and_not_into_itself(self):
        F.STORAGES["nas"]["readonly"] = False  # not known to be case-sensitive: compared as APFS does
        write(os.path.join(self.tmp.name, "Proj", "sub", "a.md"), "x")
        os.makedirs(os.path.join(self.tmp.name, "proj", "sub"), exist_ok=True)
        os.makedirs(os.path.join(self.tmp.name, "out"))
        with self.assertRaises(F.Refused):  # as a case-insensitive disk compares
            F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "Proj"}], "dst": {"s": "nas", "p": "proj/sub"}})
        F.open_db(os.path.join(self.tmp.name, "state", "fh.db"))
        try:
            F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "Proj"}], "dst": {"s": "nas", "p": "out"}})
            with self.assertRaises(F.Refused):  # a cancel of the first would trash what the second put there
                F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "proj"}], "dst": {"s": "nas", "p": "out"}})
            write(os.path.join(self.tmp.name, "other", "x.md"), "x")
            os.makedirs(os.path.join(self.tmp.name, "out", "Proj"), exist_ok=True)
            with self.assertRaises(F.Refused):  # below a busy target as well
                F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "other/x.md"}], "dst": {"s": "nas", "p": "out/Proj"}})
            write(os.path.join(self.tmp.name, "y1", "Report", "a.md"), "x")
            write(os.path.join(self.tmp.name, "y2", "report", "b.md"), "x")
            with self.assertRaises(F.Refused):  # twins in one request are one folder on APFS and NTFS
                F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "y1/Report"}, {"s": "nas", "p": "y2/report"}],
                                      "dst": {"s": "nas", "p": "other"}})
            write(os.path.join(self.tmp.name, "f", "env.d"), "x")  # a file named like a hidden folder
            write(os.path.join(self.tmp.name, "f", "\uff45nv.d"), "x")  # ... in another spelling
            os.makedirs(os.path.join(self.tmp.name, "f", "github_id_rsa"))  # a folder named like a key file
            for n in ["env.d", "\uff45nv.d", "github_id_rsa"]:
                with self.assertRaises(F.Refused, msg=n):  # by the name alone: it says to rename first
                    F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "f/" + n}], "dst": {"s": "nas", "p": "other"}})
            write(os.path.join(self.tmp.name, "z", "out", "a.md"), "x")
            with self.assertRaises(F.Refused):  # above a busy target ("out" holds the job's out/Proj)
                F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "z/out"}], "dst": {"s": "nas", "p": ""}})
            with self.assertRaises(F.Refused):  # a move of what a copy reads (its source "Proj")
                F.plan_transfer("t", {"op": "move", "items": [{"s": "nas", "p": "Proj/sub"}], "dst": {"s": "nas", "p": "other"}})
            with self.assertRaises(F.Refused):  # a rename of what a job writes
                F.rename({"s": "nas", "p": "out", "name": "out2"})
            os.makedirs(os.path.join(self.tmp.name, "c2"))
            self.assertEqual(len(F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "Proj"}],
                                                       "dst": {"s": "nas", "p": "c2"}})), 1)  # two copies may read one source
            F.STORAGES["nas"]["case_sensitive"] = True  # ext4: twins are two folders
            os.makedirs(os.path.join(self.tmp.name, "c3"))
            self.assertEqual(len(F.plan_transfer("t", {"op": "copy", "items": [{"s": "nas", "p": "y1/Report"}, {"s": "nas", "p": "y2/report"}],
                                                       "dst": {"s": "nas", "p": "c3"}})), 2)
            self.assertIs(F.same_name_key({"windows": True}), F.disk_key)
        finally:
            F.JOBS.clear()
            while not F.QUEUE.empty():
                F.QUEUE.get_nowait()
            F.DB.close()
            F.DB = None

    def test_rclone_errors_keep_their_meaning(self):
        """404 is missing, "permission denied" is the storage refusing (403, not a 502 retried forever)."""
        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                if "garbage" in self.path:  # a reply that is not JSON (rclone restarting)
                    self.send_response(200)
                    self.send_header("Content-Length", "3")
                    self.end_headers()
                    self.wfile.write(b"<x>")
                    return
                code, msg = ((404, "directory not found") if "missing" in self.path else
                             (500, 'error listing "work/permission denied": connection lost') if "quoted" in self.path else
                             (500, "permission denied"))
                body = json.dumps({"error": msg}).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old = F.RC
        F.RC = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            with self.assertRaises(FileNotFoundError):
                F.rc("missing", {})
            with self.assertRaises(PermissionError) as cm:
                F.rc("denied", {})
            self.assertNotIsInstance(cm.exception, F.Blocked)
            with self.assertRaises(F.RcError):
                F.rc("garbage", {})
            with self.assertRaises(F.RcError) as cm:  # a folder called "permission denied" is not a refusal
                F.rc("quoted", {})
            self.assertNotIsInstance(cm.exception, PermissionError)
        finally:
            F.RC = old
            srv.shutdown()
            srv.server_close()

    @unittest.skipIf(sys.platform == "darwin", "APFS refuses names that are not UTF-8")
    def test_names_that_are_not_utf8_are_left_out(self):
        d = os.path.join(self.tmp.name, "dl")
        os.makedirs(d)
        with open(os.fsencode(d) + b"/\xc4\xe3\xba\xc3.txt", "w") as fh:
            fh.write("x")
        write(os.path.join(d, "ok.md"), "x")
        self.assertEqual([e["name"] for e in F.list_dir(F.STORAGES["nas"], "dl", True)], ["ok.md"])
        json.dumps(F.list_dir(F.STORAGES["nas"], "dl", True)).encode()

    def test_agent_copies_in_the_trash_go_back_only_where_they_were(self):
        """Trashed before copies of the agent folders were write-blocked (main allowed it): put back under the same
        name and place they come back; anywhere else, or copied out, they stay refused (code-review 2026-12-11)."""
        nas = F.STORAGES["nas"]
        nas["readonly"] = False
        b = ".trash/20261210-101010-abcdef"
        write(os.path.join(self.tmp.name, b, "home", "agent-skills.bak", "skills", "x", "SKILL.md"), "x")
        for d in ("home", "elsewhere"):
            os.makedirs(os.path.join(self.tmp.name, d), exist_ok=True)
        item = {"s": "nas", "p": b + "/home/agent-skills.bak"}
        F._plan_transfer("t", {"op": "move", "items": [item], "dst": {"s": "nas", "p": "home"}})
        for op, dst in (("move", "elsewhere"), ("copy", "home"), ("copy", "elsewhere")):
            with self.assertRaises(F.WriteBlocked, msg=(op, dst)):
                F._plan_transfer("t", {"op": op, "items": [item], "dst": {"s": "nas", "p": dst}})
        os.makedirs(os.path.join(self.tmp.name, "home", "Agent-Skills.bak"))  # not merged into an existing copy (Fable)
        with self.assertRaises(F.WriteBlocked):
            F._plan_transfer("t", {"op": "move", "items": [item], "dst": {"s": "nas", "p": "home"}, "overwrite": True})
        self.assertFalse(F.put_back_blocked("home/agent-skills.bak"))
        for p in [".agents", "agent-skills/x", ".claude/skills/x", "Library/LaunchAgents/x.plist", ".local/bin/agent-skills.bak"]:
            self.assertTrue(F.put_back_blocked(p), p)  # the folders themselves and auto-start places stay refused

    def test_trashed_protected_items_can_be_restored(self):
        write(os.path.join(self.tmp.name, ".trash", "b1", "claude-config", "CLAUDE.md"), "x")
        F.STORAGES["nas"]["readonly"] = False
        self.assertEqual(F.resolve_write("nas", ".trash/b1/claude-config/CLAUDE.md", allow_trash=True)[1],
                         ".trash/b1/claude-config/CLAUDE.md")
        with self.assertRaises(F.WriteBlocked):
            F.resolve_write("nas", "claude-config/CLAUDE.md")

    def test_listing_errors_are_judged_by_rclones_own_words(self):
        sftp = {"id": "x", "type": "sftp", "root": "/home/u"}
        real = F.real_entries
        try:
            for err, want in [(F.RcError('error listing "404 Not Found_files/.config": connection lost', 500), "raise"),
                              (F.RcError("directory not found", 404), None),
                              (F.RcError('error listing "a": directory not found', 500), None),
                              (F.RcError("connection lost", 500), "raise")]:
                def boom(*a, **k):
                    raise err
                F.real_entries = boom
                if want == "raise":
                    with self.assertRaises(IOError):
                        F.listing_or_none(sftp, "a", False)
                else:
                    self.assertIsNone(F.listing_or_none(sftp, "a", False))
        finally:
            F.real_entries = real

    def test_pool_storages_hide_skill_state_everywhere(self):
        root = self.tmp.name
        F.STORAGES["pool"] = {"id": "pool", "type": "local", "root": root, "skills": True}
        for n in ["SKILL.md", "scripts/run.sh", "data/state.json", "NOTES"]:
            write(os.path.join(root, "claude", "nb", n), "x")
        pool = F.STORAGES["pool"]
        self.assertEqual(sorted(e["name"] for e in F.list_dir(pool, "claude/nb", True)), ["SKILL.md", "data", "scripts"])
        self.assertEqual(F.list_dir(pool, "claude/nb/data", True), [])
        out, unreadable = [], []
        F.zip_walk(pool, "claude", True, out, 1000, unreadable)
        self.assertEqual(sorted(e[0] for e in out if not e[1]), ["nb/SKILL.md", "nb/scripts/run.sh"])
        rules = F.index_rules(pool)
        self.assertTrue(rules("claude/nb/data/state.json") and rules("claude/nb/NOTES"))
        self.assertFalse(rules("claude/nb/SKILL.md"))
        with self.assertRaises(FileNotFoundError):  # check_no_links reports protected paths as missing
            F.check_no_links(pool, "claude/nb/data/state.json", want_dir=False)
        F.check_no_links(pool, "claude/nb/SKILL.md", want_dir=False)
        F.STORAGES["nas"]["readonly"] = False
        with self.assertRaises(F.Blocked):
            F.plan_transfer("t", {"op": "copy", "items": [{"s": "pool", "p": "claude/nb/data/state.json"}], "dst": {"s": "nas", "p": ""}})

    def test_case_only_rename_over_sftp_goes_through_a_temporary_name(self):
        """rclone would take the twin for an up-to-date copy and delete the only one (case-insensitive disk)."""
        calls = []
        rc, forget = F.rc, F.forget
        F.rc = lambda method, args, timeout=30: calls.append((method, args.get("srcRemote") or args.get("srcFs"),
                                                              args.get("dstRemote") or args.get("dstFs"))) or {}
        F.forget = lambda sid: None
        box = {"id": "x", "type": "sftp", "root": "/home/u"}
        kind, exposes = F.kind_of, F.exposes_blocked
        F.kind_of = lambda s, rel: None
        F.exposes_blocked = lambda s, a, b: False
        try:
            F.same_storage_rename(box, "d/Report.pdf", "d/report.pdf", False)
            F.same_storage_rename(box, "d/a.pdf", "d/b.pdf", False)
            F.same_storage_rename(box, "e/Photos", "e/photos", True)  # a folder too
        finally:
            F.rc, F.forget, F.kind_of, F.exposes_blocked = rc, forget, kind, exposes
        self.assertEqual([c[0] for c in calls], ["operations/movefile"] * 3 + ["sync/move"] * 2)
        self.assertEqual(calls[0][1], "Report.pdf")
        self.assertTrue(calls[0][2].startswith("filehub-rename-"))
        self.assertEqual((calls[1][1], calls[1][2]), (calls[0][2], "report.pdf"))
        self.assertEqual(calls[2][1:], ("a.pdf", "b.pdf"))
        self.assertIn("filehub-rename-", calls[3][2])
        self.assertTrue(calls[4][2].endswith("e/photos"))

    def test_case_only_rename_failures_put_it_back_or_say_where_it_is(self):
        box = {"id": "x", "type": "sftp", "root": "/home/u"}
        rc, forget, kind, exposes = F.rc, F.forget, F.kind_of, F.exposes_blocked
        calls, fail = [], {"n": 0}

        def fake(method, args, timeout=30):
            calls.append((args.get("srcRemote"), args.get("dstRemote")))
            if len(calls) in fail["at"]:
                raise IOError("connection lost")
            return {}
        F.rc, F.forget = fake, (lambda sid: None)
        F.kind_of = lambda s, rel: "file" if "filehub-rename-" in rel else None
        try:
            fail["at"] = {2}  # the second step fails: put back
            with self.assertRaisesRegex(IOError, "名字没有变"):
                F.same_storage_rename(box, "d/Report.pdf", "d/report.pdf", False)
            self.assertEqual((calls[2][0], calls[2][1]), (calls[0][1], "Report.pdf"))
            calls.clear()
            fail["at"] = {2, 3}  # and putting back fails too: say where it is
            with self.assertRaisesRegex(IOError, "现在叫 filehub-rename-"):
                F.same_storage_rename(box, "d/Report.pdf", "d/report.pdf", False)
            calls.clear()
            fail["at"] = {2}
            F.kind_of = lambda s, rel: (_ for _ in ()).throw(IOError("connection lost"))  # cannot even look
            with self.assertRaisesRegex(IOError, "请查看 filehub-rename-"):
                F.same_storage_rename(box, "d/Report.pdf", "d/report.pdf", False)
            F.exposes_blocked = lambda s, a, b: True  # ".config" -> tmp would expose ".config/gh"
            calls.clear()
            with self.assertRaises(F.Refused):
                F.same_storage_rename(box, ".config", ".Config", True)
            self.assertEqual(calls, [])
        finally:
            F.rc, F.forget, F.kind_of, F.exposes_blocked = rc, forget, kind, exposes

    def test_clash_prefers_the_exact_name(self):
        """Twins the disk keeps apart (file.txt, fıle.txt): the exact one is the target, not the first twin."""
        root = self.tmp.name
        write(os.path.join(root, "d", "file.txt"), "a")
        write(os.path.join(root, "d", "fıle.txt"), "b")
        nas = F.STORAGES["nas"]
        self.assertEqual(F.clash_entry(nas, "d/fıle.txt"), ("file", "fıle.txt"))
        self.assertEqual(F.clash_entry(nas, "d/file.txt"), ("file", "file.txt"))
        write(os.path.join(root, "e", "file.txt"), "a")  # ı and i are different letters on APFS / ext4
        self.assertEqual(F.clash_entry(nas, "e/fıle.txt"), (None, None))
        self.assertEqual(F.clash_entry(nas, "e/FILE.txt"), ("file", "file.txt"))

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


def write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


class LocalWrites(unittest.TestCase):
    """Writes on local (NFS) storages: pure Python, no rclone."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.a, self.b, self.app = (os.path.join(self.tmp, n) for n in ("a", "b", "app"))
        for d in (self.a, self.b, self.app):
            os.makedirs(d)
        F.STORAGES.clear()
        F.STORAGES.update({"a": {"id": "a", "type": "local", "root": self.a, "readonly": False, "kind": "data"},
                           "b": {"id": "b", "type": "local", "root": self.b, "readonly": False, "kind": "data"},
                           "ro": {"id": "ro", "type": "local", "root": self.b, "readonly": True, "kind": "data"},
                           "app": {"id": "app", "type": "local", "root": self.app, "readonly": False, "kind": "app"}})
        F.open_db(os.path.join(self.tmp, "state", "fh.db"))

    def tearDown(self):
        F.JOBS.clear()  # a queued job left here would be a busy target for later tests
        F.DB.close()
        F.DB = None
        shutil.rmtree(self.tmp)

    def test_writable(self):
        self.assertTrue(F.writable(F.STORAGES["a"]))
        self.assertFalse(F.writable(F.STORAGES["ro"]))
        self.assertFalse(F.writable(F.STORAGES["app"]))  # app volumes: read-only whatever the config says
        self.assertFalse(F.writable({"id": "x", "type": "local", "root": "/"}))  # default: read-only
        for sid in ("ro", "app"):
            with self.assertRaises(F.Refused):
                F.make_dir({"s": sid, "p": "", "name": "new"})

    def test_rename_cannot_expose_credentials(self):
        os.makedirs(os.path.join(self.a, ".config", "gh"))
        os.makedirs(os.path.join(self.a, ".config", "nvim-plain"))
        os.makedirs(os.path.join(self.a, "AppData", "Roaming", "Microsoft", "Protect"))
        os.makedirs(os.path.join(self.a, "plain", "sub"))
        with self.assertRaises(F.Refused):  # .config/gh would become cfg/gh, readable
            F.rename({"s": "a", "p": ".config", "name": "cfg"})
        with self.assertRaises(F.Refused):
            F.rename({"s": "a", "p": "AppData/Roaming/Microsoft", "name": "m"})
        self.assertTrue(F.exposes_blocked(F.STORAGES["a"], ".config", "x/cfg"))
        self.assertFalse(F.exposes_blocked(F.STORAGES["a"], ".config", "x/.config"))  # name kept: still blocked
        self.assertFalse(F.exposes_blocked(F.STORAGES["a"], "plain", "other"))
        os.rmdir(os.path.join(self.a, ".config", "gh"))
        self.assertFalse(F.exposes_blocked(F.STORAGES["a"], ".config", "cfg"))  # nothing protected inside

    def test_names(self):
        for bad in ["", ".", "..", "a/b", "a\\b", "x\x00", "tab\there", "x" * 256]:
            with self.assertRaises(F.Refused, msg=repr(bad)):
                F.check_name(bad)
        self.assertEqual(F.check_name("报告 2026.pdf"), "报告 2026.pdf")
        for blocked in [".ssh", ".env", "id_rsa", "x.pem", ".git"]:
            with self.assertRaises(F.Blocked, msg=blocked):
                F.make_dir({"s": "a", "p": "", "name": blocked})
        with self.assertRaises(ValueError):  # Windows tricks stay refused for new names too
            F.make_dir({"s": "a", "p": "", "name": "KUBE~1"})

    def test_mkdir_rename_conflict(self):
        F.make_dir({"s": "a", "p": "", "name": "docs"})
        self.assertTrue(os.path.isdir(os.path.join(self.a, "docs")))
        with self.assertRaises(F.Conflict):
            F.make_dir({"s": "a", "p": "", "name": "docs"})
        write(os.path.join(self.a, "docs", "r.txt"), "1")
        write(os.path.join(self.a, "docs", "s.txt"), "2")
        F.rename({"s": "a", "p": "docs/r.txt", "name": "r2.txt"})
        self.assertEqual(read(os.path.join(self.a, "docs", "r2.txt")), "1")
        with self.assertRaises(F.Conflict):  # never replaces by renaming
            F.rename({"s": "a", "p": "docs/r2.txt", "name": "s.txt"})
        with self.assertRaises(F.Blocked):
            F.rename({"s": "a", "p": "docs/r2.txt", "name": ".env"})
        with self.assertRaises(F.Refused):
            F.rename({"s": "a", "p": "", "name": "x"})
        F.rename({"s": "a", "p": "docs", "name": "papers"})
        self.assertTrue(os.path.isfile(os.path.join(self.a, "papers", "s.txt")))

    def test_trash_and_purge(self):
        write(os.path.join(self.a, "d", "f.txt"), "keep me")
        write(os.path.join(self.a, ".trash", "someones-own-folder", "x"), "not ours")  # e.g. media/.trash/ai-manju-…
        batch = F.trash_batch()
        moved = F.move_to_trash(F.STORAGES["a"], "d/f.txt", batch)
        self.assertEqual(moved, f".trash/{batch}/d/f.txt")
        self.assertFalse(os.path.exists(os.path.join(self.a, "d", "f.txt")))
        self.assertEqual(read(os.path.join(self.a, moved)), "keep me")
        with self.assertRaises(F.Refused):  # nothing may be written into the trash by hand
            F.resolve_write("a", f".trash/{batch}")
        with self.assertRaises(F.Refused):
            F.make_dir({"s": "a", "p": ".trash", "name": "x"})
        self.assertEqual(F.purge_trash(), [])  # fresh: kept
        later = time.time() + 31 * 86400
        self.assertEqual(F.purge_trash(now=later), [("a", batch)])
        self.assertFalse(os.path.exists(os.path.join(self.a, ".trash", batch)))
        self.assertEqual(read(os.path.join(self.a, ".trash", "someones-own-folder", "x")), "not ours")
        other = os.path.join(self.tmp, "outside", "20200101-000000-abcdef")  # a linked .trash is never followed
        os.makedirs(other)
        os.symlink(os.path.dirname(other), os.path.join(self.b, ".trash"))
        F.purge_trash(now=time.time() + 31 * 86400)
        self.assertTrue(os.path.isdir(other))
        # The hidden trash is not listed unless asked for.
        self.assertNotIn(".trash", [e["name"] for e in F.list_dir(F.STORAGES["a"], "", hidden=False)])

    def test_upload(self):
        F.upload(F.STORAGES["a"], "u.bin", 5, io.BytesIO(b"hello"), False, "t")
        self.assertEqual(read(os.path.join(self.a, "u.bin")), "hello")
        with self.assertRaises(F.Conflict):
            F.upload(F.STORAGES["a"], "u.bin", 3, io.BytesIO(b"new"), False, "t")
        F.upload(F.STORAGES["a"], "u.bin", 3, io.BytesIO(b"new"), True, "t")
        self.assertEqual(read(os.path.join(self.a, "u.bin")), "new")
        old = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(self.a, ".trash")) for f in fs]
        self.assertEqual([read(p) for p in old], ["hello"])  # the replaced file went to the trash
        with self.assertRaises(IOError):  # body shorter than its length: nothing is left behind
            F.upload(F.STORAGES["a"], "short.bin", 10, io.BytesIO(b"abc"), False, "t")
        self.assertEqual(sorted(os.listdir(self.a)), [".trash", "u.bin"])

    def test_case_twins_conflict(self):
        """On the Macs and Windows "A.txt" would replace "a.txt": a twin that differs only in case conflicts."""
        write(os.path.join(self.a, "Report.pdf"), "old")
        with self.assertRaises(F.Conflict) as c:
            F.upload(F.STORAGES["a"], "report.PDF", 3, io.BytesIO(b"new"), False, "t")
        self.assertEqual(c.exception.names, ["Report.pdf"])
        with self.assertRaises(F.Conflict):
            F.make_dir({"s": "a", "p": "", "name": "REPORT.pdf"})
        F.rename({"s": "a", "p": "Report.pdf", "name": "report.pdf"})  # case-only rename of itself: fine
        self.assertEqual(os.listdir(self.a), ["report.pdf"])
        F.upload(F.STORAGES["a"], "REPORT.pdf", 3, io.BytesIO(b"new"), True, "t")  # overwrite trashes the twin
        self.assertEqual(sorted(os.listdir(self.a)), [".trash", "REPORT.pdf"])

    def test_transfer_plan_checks(self):
        write(os.path.join(self.a, "d", "f.txt"))
        write(os.path.join(self.b, "d", "f.txt"))
        F.QUEUE.queue.clear()
        with self.assertRaises(F.Refused):  # into itself
            F.plan_transfer("t", {"op": "move", "items": [{"s": "a", "p": "d"}], "dst": {"s": "a", "p": "d"}})
        with self.assertRaises(F.Refused):  # read-only target
            F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "d"}], "dst": {"s": "app", "p": ""}})
        with self.assertRaises(F.Refused):  # moving out of a read-only storage
            F.plan_transfer("t", {"op": "move", "items": [{"s": "ro", "p": "d"}], "dst": {"s": "a", "p": ""}})
        with self.assertRaises(F.Refused):  # a whole storage
            F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": ""}], "dst": {"s": "b", "p": ""}})
        with self.assertRaises(F.Conflict) as c:  # exists: ask first
            F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "d"}], "dst": {"s": "b", "p": ""}})
        self.assertEqual(c.exception.names, ["d"])
        self.assertTrue(F.QUEUE.empty())  # nothing queued when refused
        jobs = F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "d"}], "dst": {"s": "b", "p": ""}, "overwrite": True})
        self.assertEqual(len(jobs), 1)
        F.QUEUE.queue.clear()

    def test_digest_stops_on_cancel(self):
        """QA #4: a cancel during verify ends the job instead of reading the whole file."""
        write(os.path.join(self.a, "big.bin"), "x" * (3 << 20))
        job = {"id": 987654}
        F.CANCEL.add(job["id"])
        try:
            with self.assertRaises(F.Cancelled):
                F.file_digest(F.STORAGES["a"], "big.bin", job)
        finally:
            F.CANCEL.discard(job["id"])
        self.assertEqual(len(F.file_digest(F.STORAGES["a"], "big.bin", job)), 64)

    def test_rclone_filter_matches_blocklist(self):
        flt = F.rclone_filter()
        rules = flt["FilterRule"]
        allow = [i for i, r in enumerate(rules) if r.startswith("+ ")]
        self.assertEqual(len(allow), 4)  # model files, code/media files, then a skill folder's scripts and plain docs:
        # all after every folder rule
        self.assertTrue(all(not r.endswith("/**") for r in rules[allow[0]:]))
        dirs = [re.compile(r[len("- {{(?i)"):-len("}}/**")], re.I) for r in rules if r.startswith("- {{(?i)") and r.endswith("}}/**")]
        for n in [".ssh", ".ssh copy", ".kube.bak", ".aws.zip", ".gnupg_backup", ".codex 2", "copy of .docker", ".ssh 副本",
                  ".config/gh copy", "microsoft/credentials.old"]:
            self.assertTrue(any(d.fullmatch(n) for d in dirs), n)
        self.assertLess(len(rules), 80)  # one rule a head, not one a folder name (main: one a folder, 150)
        self.assertIn("- {{(?i)library/launchagents}}/**", rules)
        self.assertNotIn("IgnoreCase", flt)  # each rule has its own case flag (camelCase is case-sensitive)

    def test_static_rules_take_trailing_blanks(self):
        """rclone's own rules hide what hide_fold() hides at a name's end, not only the snapshot (Fable 2026-12-10)."""
        rules = F.rclone_filter()["FilterRule"]
        files = [re.compile(r[len("- {{"):-len("}}")]) for r in rules if r.startswith("- {{(?i)(?:(copy of |#)?") and not r.endswith("/**")]
        self.assertEqual(len(files), 1)
        for n in ["auth.json", "auth.json.", "auth.json\u00a0", "server.pem \u3000", "fish_history ."]:
            self.assertTrue(files[0].fullmatch(n), repr(n))
        dirs = [re.compile(r[len("- {{"):-len("}}/**")]) for r in rules if r.startswith("- {{(?i)(copy of )?(") and r.endswith("}}/**")]
        self.assertTrue(any(d.fullmatch(".ssh\u00a0") for d in dirs))

    def test_a_read_only_state_volume_still_starts(self):
        if os.geteuid() == 0:
            self.skipTest("root writes anyway")
        old = F.DB
        d = os.path.join(self.tmp, "ro-state")
        F.open_db(os.path.join(d, "fh.db"))
        F.DB.close()
        for n in os.listdir(d):
            os.chmod(os.path.join(d, n), 0o444)
        os.chmod(d, 0o555)
        try:
            F.open_db(os.path.join(d, "fh.db"))  # no exception: reads are served, writes kept for later
            F.DB.close()
        finally:
            os.chmod(d, 0o755)
            F.DB = old

    def test_write_blocked(self):
        """Auto-start and auto-executed locations: readable, never writable, at any depth."""
        for p in [".local/share/systemd/user/x.service", ".config/tmux/tmux.conf", ".local/share/nvim/site/plugin/x.lua",
                  ".config/vim/vimrc", ".config/powershell/Microsoft.PowerShell_profile.ps1", ".config/lesskey"]:
            self.assertTrue(F.write_blocked(p), p)  # code-review 2026-12-10
        rules = F.rclone_filter(src="restore/Roaming", land="AppData/Roaming")["FilterRule"]
        self.assertIn("- /{{(?i)microsoft/windows/start menu/programs/startup}}/**", rules)  # where it lands
        rules = F.rclone_filter(src="backup/.config.bak")["FilterRule"]
        self.assertTrue(any(r.startswith("- /{{(?i)(copy of )?(gh)") for r in rules))  # a copy of .config: gh below it
        for p in ["Library/LaunchAgents/x.plist", "library/launchagents", ".config/systemd/user/a.service", ".local/bin/x",
                  "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/a.lnk", ".gitconfig", "old/.bash_logout",
                  "Documents/WindowsPowerShell/profile.ps1", ".config/autostart/x.desktop", ".bash_aliases", ".cargo/env",
                  ".local/lib/python3.12/site-packages/evil.pth", ".ipython/profile_default/startup/a.py"]:
            self.assertTrue(F.write_blocked(p), p)
        self.assertTrue(F.write_blocked("proj/.venv/lib/python3.13/site-packages/evil.pth"))
        for p in ["Library/Mobile Documents/x", ".config/nvim2", "bin/tool", "projects/.local/share/x", "Documents/a.ps1",
                  "models/resnet50.pth", "ckpt/epoch10.PTH", "site-packages-notes/x.pth"]:
            self.assertFalse(F.write_blocked(p), p)
        os.makedirs(os.path.join(self.a, "Library"))
        with self.assertRaises(F.WriteBlocked):
            F.make_dir({"s": "a", "p": "Library", "name": "LaunchAgents"})
        with self.assertRaises(F.WriteBlocked):
            F.resolve_write("a", ".gitconfig")
        # A folder holding systemd/user may not become .config, nor one holding LaunchAgents become Library.
        write(os.path.join(self.a, "cfg", "systemd", "user", "evil.service"))
        write(os.path.join(self.a, "u", "lib", "LaunchAgents", "x.plist"))
        with self.assertRaises(F.WriteBlocked):
            F.rename({"s": "a", "p": "cfg", "name": ".config"})
        with self.assertRaises(F.WriteBlocked):
            F.rename({"s": "a", "p": "u/lib", "name": "library"})
        F.rename({"s": "a", "p": "u/lib", "name": "lib2"})  # any other name is fine
        write(os.path.join(self.a, "pkgs", "evil.pth"), "import os")
        with self.assertRaises(F.WriteBlocked):  # a folder of .pth files may not become site-packages
            F.rename({"s": "a", "p": "pkgs", "name": "site-packages"})
        self.assertTrue(F.forms_write_blocked(F.STORAGES["a"], "pkgs", "venv/lib/site-packages"))  # nor be merged into one
        self.assertFalse(F.forms_write_blocked(F.STORAGES["a"], "pkgs", "venv/lib/pkgs"))
        with self.assertRaises(F.WriteBlocked):  # trashing a launch agent is a write there too
            F.resolve_write("a", "Library/LaunchAgents/x.plist")

    def test_malformed_requests(self):
        for body in [{"op": "copy", "items": ["a"], "dst": {"s": "a", "p": ""}}, {"op": "copy", "items": [{"s": "a", "p": "x"}], "dst": "a"}]:
            with self.assertRaises(ValueError):
                F.plan_transfer("t", body)

    def test_audit_persisted(self):
        F.audit("demo-user", "mkdir", "a", "docs", "ok")
        F.audit("demo-user", "copy", "a", "docs", "ok", "b", "")
        rows = F.audit_view()
        self.assertEqual([r["action"] for r in rows], ["copy", "mkdir"])
        self.assertEqual(rows[0]["dst_storage"], "b")


RCLONE_BIN = os.environ.get("RCLONE") or shutil.which("rclone")


class SkillReads(unittest.TestCase):
    """Over HTTP on a home: a skill's state file is refused with 403 and audited as blocked (not logged as
    a download), a copy of it is refused the same way, and /file says what the save would be refused for."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.a = os.path.join(self.tmp, "a")
        os.makedirs(self.a)
        F.STORAGES.clear()
        F.STORAGES.update({"a": {"id": "a", "type": "local", "root": self.a, "readonly": False, "kind": "host", "home": True}})
        F.open_db(os.path.join(self.tmp, "state", "fh.db"))
        for n in ["SKILL.md", "cookies.txt", "data/state.json"]:
            write(os.path.join(self.a, ".claude", "skills", "x", n), "x")
        write(os.path.join(self.a, ".trash", "b1", "notes.md"), "n")
        write(os.path.join(self.a, "proj", "environment", "notes.md"), "n")
        write(os.path.join(self.a, "notes.md"), "n")
        self.srv = F.Server(("127.0.0.1", 0), F.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        F.DB.close()
        F.DB = None
        shutil.rmtree(self.tmp)

    def get(self, p):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        c.request("GET", "/file?" + urllib.parse.urlencode({"s": "a", "p": p, "dl": "1"}), headers={"X-Filehub-User": "alice"})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status, r.getheader("X-Write-Blocked")

    def post_json(self, path, body):
        data = json.dumps(body).encode()
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        c.request("POST", path, body=data, headers={"X-Filehub-User": "alice", "Content-Type": "application/json"})
        r = c.getresponse()
        out = json.loads(r.read() or b"{}")
        c.close()
        return r.status, out

    def test_protected_reads_are_audited_as_blocks_or_as_missing(self):
        write(os.path.join(self.a, ".ssh", "id_rsa"), "k")
        self.assertEqual(self.get(".ssh/id_rsa")[0], 403)
        self.assertEqual(F.audit_view()[0]["result"], "blocked")
        self.assertEqual(self.get(".ssh/gone")[0], 403)
        self.assertEqual((F.audit_view()[0]["path"], F.audit_view()[0]["result"]), (".ssh/gone", "blocked"))  # the same row

    def test_space_answers_a_protected_path_like_list(self):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        c.request("GET", "/space?" + urllib.parse.urlencode({"s": "a", "p": ".ssh"}), headers={"X-Filehub-User": "alice"})
        r = c.getresponse()
        body = json.loads(r.read())
        c.close()
        self.assertEqual((r.status, body["error"]), (403, F.BLOCKED_MSG))
        write(os.path.join(self.a, "proj", "env.d", "prod.env"), "k")  # hidden as a folder only
        got = []
        for p in ["proj/env.d", "proj2/env.d"]:  # there or not: as /list answers
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
            c.request("GET", "/space?" + urllib.parse.urlencode({"s": "a", "p": p}), headers={"X-Filehub-User": "alice"})
            r = c.getresponse()
            got.append((r.status, json.loads(r.read())))
            c.close()
        self.assertEqual(got, [(404, {"ok": False, "error": "不存在"})] * 2)

    def test_bodies_that_cannot_be_stored_are_refused(self):
        self.assertEqual(self.post("/trash", {"items": [{"s": "a", "p": "x\udc80y"}]}), 400)

    def test_hidden_names_answer_the_same_whether_they_exist(self):
        write(os.path.join(self.a, "proj", "kubeconfigs", "prod.yaml"), "k")
        write(os.path.join(self.a, ".claude", "skills", "x", "kubeconfigs", "a.yaml"), "k")
        answers = [self.post_json("/trash", {"items": [{"s": "a", "p": p}]}) for p in ["proj/kubeconfigs", "proj2/kubeconfigs"]]
        self.assertEqual([a[0] for a in answers], [403, 403])
        self.assertEqual(answers[0][1], answers[1][1])
        self.assertTrue(os.path.exists(os.path.join(self.a, "proj", "kubeconfigs", "prod.yaml")))
        self.assertEqual(self.get(".claude/skills/x/kubeconfigs")[0], 403)  # a hidden folder: like a hidden file
        self.assertEqual(self.get(".claude/skills/x/gone")[0], 403)

    def test_state_file_is_403_and_audited(self):
        self.assertEqual(self.get(".claude/skills/x/data/state.json"), (403, None))  # only the skill rule hides it
        row = F.audit_view()[0]
        self.assertEqual((row["action"], row["path"], row["result"]), ("file", ".claude/skills/x/data/state.json", "blocked"))
        self.assertEqual(self.get(".claude/skills/x/data"), (400, None))  # a folder: not a file, not a block
        self.assertEqual(self.get(".claude/skills/x/cookies.txt"), (403, None))
        row = F.audit_view()[0]
        self.assertEqual((row["action"], row["path"], row["result"]), ("file", ".claude/skills/x/cookies.txt", "blocked"))
        self.assertEqual(self.get(".claude/skills/x/SKILL.md"), (200, "1"))
        self.assertEqual(F.audit_view()[0]["result"], "ok")
        with self.assertRaises(F.Blocked):
            F.plan_transfer("alice", {"op": "copy", "items": [{"s": "a", "p": ".claude/skills/x/cookies.txt"}], "dst": {"s": "a", "p": "proj"}})

    def test_write_blocked_header_matches_the_save(self):
        self.assertEqual(self.get(".trash/b1/notes.md"), (200, "trash"))
        self.assertEqual(self.get("proj/environment/notes.md"), (200, "1"))  # its folder is a WRITE_BLOCKED_FILES name
        self.assertEqual(self.get("notes.md"), (200, None))

    def post(self, path, body):
        data = json.dumps(body).encode()
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        c.request("POST", path, body=data, headers={"X-Filehub-User": "alice", "Content-Type": "application/json"})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def test_refused_transfer_audits_the_refused_item(self):
        status = self.post("/transfer", {"op": "copy", "dst": {"s": "a", "p": "proj"},
                                         "items": [{"s": "a", "p": "notes.md"}, {"s": "a", "p": ".claude/skills/x/cookies.txt"}]})
        self.assertEqual(status, 403)
        row = F.audit_view()[0]
        self.assertEqual((row["action"], row["path"], row["result"]), ("transfer", ".claude/skills/x/cookies.txt", "blocked"))

    def test_missing_protected_source_is_403_like_an_existing_one(self):
        for p in [".claude/skills/x/cookies.txt", ".claude/skills/x/gone.json"]:
            with self.assertRaises(F.Blocked, msg=p):
                F.plan_transfer("alice", {"op": "copy", "items": [{"s": "a", "p": p}], "dst": {"s": "a", "p": "proj"}})
        # the same answer and the same audit row, there or not
        self.assertEqual(self.post("/transfer", {"op": "copy", "dst": {"s": "a", "p": "proj"},
                                                 "items": [{"s": "a", "p": "notes/tokens.md"}]}), 403)
        row = F.audit_view()[0]
        self.assertEqual((row["path"], row["result"]), ("notes/tokens.md", "blocked"))
        with self.assertRaises(FileNotFoundError):
            F.plan_transfer("alice", {"op": "copy", "items": [{"s": "a", "p": "gone.md"}], "dst": {"s": "a", "p": "proj"}})

    def test_copying_agents_says_where_to_edit(self):
        write(os.path.join(self.a, "backup", ".agents", "skills", "y", "SKILL.md"), "x")
        with self.assertRaisesRegex(F.WriteBlocked, "上下文"):
            F.plan_transfer("alice", {"op": "copy", "items": [{"s": "a", "p": "backup/.agents"}], "dst": {"s": "a", "p": ""}})


class JobsView(unittest.TestCase):
    def test_failed_and_cancelled_leave_after_a_day(self):
        now = 1_000_000
        jobs = {1: {"id": 1, "state": "failed", "finished": now - F.FAILED_SHOWN_S - 1},
                2: {"id": 2, "state": "cancelled", "finished": now - 60},
                3: {"id": 3, "state": "done", "finished": now - 10 * F.FAILED_SHOWN_S},
                4: {"id": 4, "state": "cancelled", "finished": now - F.FAILED_SHOWN_S - 1}}
        with mock.patch.dict(F.JOBS, jobs, clear=True):
            self.assertEqual([j["id"] for j in F.jobs_view(now)], [3, 2])


@unittest.skipUnless(RCLONE_BIN, "no rclone binary")
class Transfers(unittest.TestCase):
    """copy/move jobs through a real `rclone rcd`, between two local storages, and the HTTP layer."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0))
            port = so.getsockname()[1]
        cls.saved = (F.RCLONE, F.RC_PORT, F.RC, F.RCLONE_CONF)
        F.RCLONE, F.RC_PORT, F.RC = RCLONE_BIN, port, f"http://127.0.0.1:{port}"
        F.RCLONE_CONF = os.path.join(cls.tmp, "rclone.conf")
        F.STORAGES.clear()
        F.open_db(os.path.join(cls.tmp, "fh.db"))
        cls.proc = F.start_rclone()
        for _ in range(F.JOB_SLOTS):
            threading.Thread(target=F.job_worker, daemon=True).start()
        cls.server = F.Server(("127.0.0.1", 0), F.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        F.QUEUE = queue.Queue()  # the workers stay blocked on the old queue: later tests' jobs are theirs alone
        F.JOBS.clear()
        F.RCLONE, F.RC_PORT, F.RC, F.RCLONE_CONF = cls.saved
        cls.proc.terminate()
        cls.proc.wait()
        F.DB.close()
        F.DB = None
        shutil.rmtree(cls.tmp)

    def setUp(self):
        self.a, self.b = tempfile.mkdtemp(dir=self.tmp), tempfile.mkdtemp(dir=self.tmp)
        F.STORAGES.clear()
        F.STORAGES.update({"a": {"id": "a", "type": "local", "root": self.a, "readonly": False, "kind": "data"},
                           "b": {"id": "b", "type": "local", "root": self.b, "readonly": False, "kind": "data"}})

    def wait(self, ids):
        for _ in range(200):
            states = [F.JOBS[i]["state"] for i in ids]
            if all(s in ("done", "failed", "cancelled") for s in states):
                return [F.JOBS[i] for i in ids]
            time.sleep(0.1)
        self.fail("jobs did not finish")

    def tree(self, root):
        return sorted(os.path.relpath(os.path.join(dp, f), root) for dp, _, fs in os.walk(root) for f in fs)

    def test_copies_out_of_a_skills_pool_carry_docs_and_code_only(self):
        F.STORAGES["a"]["skills"] = True
        try:
            for n in ["SKILL.md", "scripts/run.sh", "data/state.json", "NOTES"]:
                write(os.path.join(self.a, "claude", "nb", n), "x")
            write(os.path.join(self.a, "claude", "README.txt"), "x")  # the pool's own folder: plain files
            write(os.path.join(self.a, "claude", "added_tokens.json"), "x")  # (model files by exact name too)
            for src, want in [("claude/nb", ["nb/SKILL.md", "nb/scripts/run.sh"]),
                              ("claude", ["claude/README.txt", "claude/added_tokens.json", "claude/nb/SKILL.md", "claude/nb/scripts/run.sh"])]:
                os.makedirs(os.path.join(self.b, src.replace("/", "_")))
                [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": src}], "dst": {"s": "b", "p": src.replace("/", "_")}}))
                self.assertEqual(job["state"], "done", job.get("error"))
                self.assertEqual(self.tree(os.path.join(self.b, src.replace("/", "_"))), want)
        finally:
            F.STORAGES["a"].pop("skills")

    def test_a_deleted_folder_goes_back_where_it_was(self):
        """~/.local/share holds nvim/ (write-blocked below it): deleted, it may go back exactly there (code-review)."""
        write(os.path.join(self.b, ".local", "share", "nvim", "site", "x.lua"), "1")
        write(os.path.join(self.b, ".local", "share", "notes.md"), "1")
        F.move_to_trash(F.STORAGES["b"], ".local/share", "20261210-000000-abcdef")
        with self.assertRaises(F.WriteBlocked):  # anywhere else it forms .local/share/nvim: refused
            F.plan_transfer("t", {"op": "copy", "items": [{"s": "b", "p": ".trash/20261210-000000-abcdef/.local/share"}],
                                  "dst": {"s": "b", "p": ".local"}})
        [job] = self.wait(F.plan_transfer("t", {"op": "move", "items": [{"s": "b", "p": ".trash/20261210-000000-abcdef/.local/share"}],
                                                "dst": {"s": "b", "p": ".local"}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertTrue(os.path.exists(os.path.join(self.b, ".local", "share", "nvim", "site", "x.lua")))
        write(os.path.join(self.b, "cfg", ".config", "tmux", "tmux.conf"), "x")
        with self.assertRaises(F.WriteBlocked):  # renamed away, it could not be renamed back
            F.rename({"s": "b", "p": "cfg/.config", "name": "config-old"})
        # where ".Trash" is an ordinary folder (case-sensitive disk) it is no trash to put back from (Fable 2026-12-10)
        F.STORAGES["b"]["case_sensitive"] = True
        try:
            write(os.path.join(self.b, ".Trash", "20261210-120000-abcdef", ".config", "systemd", "user", "evil.service"), "x")
            with self.assertRaises(F.WriteBlocked):
                F.plan_transfer("t", {"op": "move", "items": [{"s": "b", "p": ".Trash/20261210-120000-abcdef/.config"}],
                                      "dst": {"s": "b", "p": ""}})
        finally:
            F.STORAGES["b"].pop("case_sensitive")
        self.assertEqual(F.trash_origin(F.STORAGES["b"], ".Trash/20261210-120000-abcdef/.config"), ".config")  # APFS-like: the trash

    def test_an_unreadable_folder_is_left_out_not_fatal(self):
        """The copy could not read it either: it is left out and counted, the rest is copied."""
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        write(os.path.join(self.a, "proj", "ok.md"), "1")
        write(os.path.join(self.a, "proj", "locked", "x.md"), "2")
        os.chmod(os.path.join(self.a, "proj", "locked"), 0)
        try:
            [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "proj"}], "dst": {"s": "b", "p": ""}}))
        finally:
            os.chmod(os.path.join(self.a, "proj", "locked"), 0o755)
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(os.path.join(self.b, "proj")), ["ok.md"])
        self.assertEqual(job["left_out"], 1)

    def test_a_merge_leaves_out_names_that_meet_a_protected_twin(self):
        """sshkeys/ merged into a folder holding a hidden sshKeys/: on APFS or NTFS that is the same folder."""
        write(os.path.join(self.b, "backup", "x", "sshKeys", "notes.txt"), "theirs")
        write(os.path.join(self.a, "x", "sshkeys", "notes.txt"), "ours")
        write(os.path.join(self.a, "x", "ok.md"), "1")
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "x"}], "dst": {"s": "b", "p": "backup"},
                                               "overwrite": True}))
        self.assertEqual(job["state"], "done", job.get("error"))
        with open(os.path.join(self.b, "backup", "x", "sshKeys", "notes.txt")) as fh:
            self.assertEqual(fh.read(), "theirs")
        self.assertIn("ok.md", self.tree(os.path.join(self.b, "backup", "x")))
        self.assertEqual(job["left_out"], 1)

    def test_a_target_that_appears_while_counting_is_not_merged_into(self):
        write(os.path.join(self.a, "photos", "a.jpg"), "1")
        old = F.tighten_filter
        for make, msg in [(lambda: os.makedirs(os.path.join(self.b, "photos")), "出现了同名文件夹"),
                          (lambda: write(os.path.join(self.b, "photos"), "f"), "同名的文件")]:
            def counting(job, s, rel, flt, into=None, make=make, land=None):
                make()
                return flt, 0, False
            F.tighten_filter = counting
            try:
                job = {"id": 997, "op": "copy", "user": "t", "spec": {"src": {"s": "a", "p": "photos"}, "dst": {"s": "b", "p": ""}, "dir": True}}
                with self.assertRaises(F.Refused) as cm:
                    F.run_transfer(job)
                self.assertIn(msg, str(cm.exception))
                self.assertFalse(job["created_target"])
            finally:
                F.tighten_filter = old
                p = os.path.join(self.b, "photos")
                shutil.rmtree(p) if os.path.isdir(p) else os.unlink(p)

    def test_agent_folders_go_along_into_the_nas_only(self):
        """Their skill state stays behind by the static rules too (what appears after the listing meets only those)."""
        state = ["state.json", "README.session", "Makefile.state.json", "agents/openai.yaml", "tokenizer.json", "vocab.json"]
        for n in [".agents/skills/x/SKILL.md", ".agents/skills/x/LICENSE", ".agents/skills/x/requirements.txt",
                  ".agents/skills/x/merges.txt", "claude-config/README.md", "a.md",
                  # agent-skills goes along with its skills' state left out; the vendor cache stays (code-review 2026-12-11)
                  "agent-skills/README.md", "agent-skills/skills/y/SKILL.md", "agent-skills/skills/y/data/history.jsonl",
                  "agent-skills/skills/y/agents/openai.yaml", ".cache/agent-skills/vendor/v@1/SKILL.md",
                  ".cache/agent-skills/vendor/v@1/state.json", ".cache/pip/x.txt",
                  # copies of them, as blocked() reads them (code-review 2026-12-11)
                  "agent-skills.bak/skills/y/SKILL.md", "agent-skills.bak/skills/y/data/history.jsonl", ".agents (1)/skills/x/state.json",
                  ".agents (1)/skills/x/SKILL.md", "claude-config/skills copy/z/oauth.yaml", ".cache/agent-skills.bak/vendor/v@1/SKILL.md",
                  ".agents/skills-archive/n/data/state.json", ".agents/skills-archive/n/SKILL.md"] + [".agents/skills/x/" + n for n in state]:
            write(os.path.join(self.a, "proj", n), "x")
        kept = [p for p, d in F.kept_entries({"id": 0}, F.STORAGES["a"], "proj", F.rclone_filter(src="proj", agents=False)) if not d]
        self.assertEqual(sorted(kept), [".agents (1)/skills/x/SKILL.md", ".agents/skills-archive/n/SKILL.md", ".agents/skills/x/LICENSE",
                                        ".agents/skills/x/SKILL.md",
                                        ".agents/skills/x/merges.txt", ".agents/skills/x/requirements.txt", ".cache/pip/x.txt", "a.md",
                                        "agent-skills.bak/skills/y/SKILL.md", "agent-skills/README.md",
                                        "agent-skills/skills/y/SKILL.md", "claude-config/README.md"])
        self.assertEqual(sorted(kept), sorted(p for p in kept if not F.blocked("proj/" + p, False)))
        self.assertFalse(F.blocked("proj/.agents/skills/x/merges.txt", False))  # shown there: copied as well
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "proj"}], "dst": {"s": "b", "p": ""}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(os.path.join(self.b, "proj")), sorted(kept))
        with self.assertRaises(F.WriteBlocked):  # but not renamed there: the state would show under the new name
            F.rename({"s": "b", "p": "proj/.agents", "name": "agents"})
        F.STORAGES["b"]["kind"] = "host"
        try:
            os.makedirs(os.path.join(self.b, "h"))
            [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "proj"}], "dst": {"s": "b", "p": "h"}}))
            self.assertEqual(job["state"], "done", job.get("error"))
            self.assertEqual(self.tree(os.path.join(self.b, "h", "proj")), [".cache/pip/x.txt", "a.md"])
        finally:
            F.STORAGES["b"]["kind"] = "data"

    def test_a_cancel_trashes_the_target_instead_of_deleting_it(self):
        write(os.path.join(self.b, "photos", "theirs.jpg"), "2")
        job = {"id": 996, "created_target": True, "spec": {"src": {"s": "a", "p": "photos"}, "dst": {"s": "b", "p": ""}, "dir": True}}
        self.assertTrue(F.drop_unverified_target(job))
        self.assertFalse(os.path.exists(os.path.join(self.b, "photos")))
        self.assertEqual([p for p in self.tree(os.path.join(self.b, ".trash"))], [p for p in self.tree(os.path.join(self.b, ".trash"))
                                                                                     if p.endswith("photos/theirs.jpg")])
        self.assertEqual(len(self.tree(os.path.join(self.b, ".trash"))), 1)
        row = F.DB.execute("SELECT action, path, dst_path, detail FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row[:2], ("trash", "photos"))
        self.assertTrue(row[2].startswith(".trash/") and row[2].endswith("/photos"), row)
        self.assertEqual(row[3], "cancelled job 996")

    def ask(self, method, path, body=None):
        """Status, body (link names made equal) and the audit rows the request added."""
        with F.DB_LOCK:
            n = F.DB.execute("SELECT MAX(id) FROM audit").fetchone()[0] or 0
        code, out = self.call(method, path, body, {"Content-Type": "application/json"})
        with F.DB_LOCK:
            rows = F.DB.execute("SELECT action, result FROM audit WHERE id > ? ORDER BY id", (n,)).fetchall()
        return code, json.dumps(out, ensure_ascii=False).replace("l1", "L").replace("l2", "L"), rows

    def test_links_answer_the_same_whatever_is_behind_them(self):
        """/trash, /transfer and /file through a link: one answer whether something is behind it (Fable 2026-12-10)."""
        full, empty = tempfile.mkdtemp(dir=self.tmp), tempfile.mkdtemp(dir=self.tmp)
        write(os.path.join(full, "f.md"), "x")
        os.makedirs(os.path.join(full, "kubeconfigs"))
        os.makedirs(os.path.join(full, ".agents", "skills", "x", "state.json"))
        os.symlink(full, os.path.join(self.a, "l1"))
        os.symlink(empty, os.path.join(self.a, "l2"))
        for p in ["f.md", "kubeconfigs", ".agents/skills/x/state.json"]:
            got = [self.ask("POST", "/trash", json.dumps({"items": [{"s": "a", "p": f"{l}/{p}"}]})) for l in ("l1", "l2")]
            self.assertEqual(got[0], got[1], p)
            got = [self.ask("POST", "/transfer", json.dumps({"op": "copy", "items": [{"s": "a", "p": f"{l}/{p}"}], "dst": {"s": "b", "p": ""}}))
                   for l in ("l1", "l2")]
            self.assertEqual(got[0], got[1], p)
            got = [self.ask("GET", "/file?" + urllib.parse.urlencode({"s": "a", "p": f"{l}/{p}"})) for l in ("l1", "l2")]
            self.assertEqual(got[0], got[1], p)
        self.assertEqual(sorted(os.listdir(full)), [".agents", "f.md", "kubeconfigs"])

    def test_plans_at_once_for_one_target_queue_one_job(self):
        write(os.path.join(self.a, "race", "a.md"), "x")
        orig = F.new_job

        def slow(*a):
            time.sleep(0.1)
            return orig(*a)
        got = []

        def plan():
            try:
                got.append(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "race"}], "dst": {"s": "b", "p": ""}}))
            except F.Refused:
                got.append(None)
        F.new_job = slow
        try:
            threads = [threading.Thread(target=plan) for _ in range(4)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()
        finally:
            F.new_job = orig
        ids = [g for g in got if g]
        self.assertEqual(len(ids), 1, got)
        self.wait(ids[0])

    def test_a_cancelled_merge_keeps_the_target(self):
        write(os.path.join(self.a, "m", "new.md"), "1")
        write(os.path.join(self.b, "m", "mine.md"), "2")
        old = F.rc_job

        def cancel_copy(job, phase, method, args):
            if phase == "copy":
                raise F.Cancelled
            return old(job, phase, method, args)
        F.rc_job = cancel_copy
        try:
            job = {"id": 997, "op": "copy", "user": "t", "state": "running",
                   "spec": {"src": {"s": "a", "p": "m"}, "dst": {"s": "b", "p": ""}, "dir": True, "overwrite": True}}
            with self.assertRaises(F.Cancelled):
                F.run_transfer(job)
            self.assertFalse(job["created_target"])
            self.assertFalse(F.drop_unverified_target(job))
            self.assertEqual(self.tree(os.path.join(self.b, "m")), ["mine.md"])
        finally:
            F.rc_job = old

    def test_a_failed_clean_up_after_a_cancel_says_so(self):
        write(os.path.join(self.b, "photos", "part.jpg"), "1")
        write(os.path.join(self.b, ".trash"), "not a folder")
        job = {"id": 995, "user": "t", "created_target": True, "spec": {"src": {"s": "a", "p": "photos"}, "dst": {"s": "b", "p": ""}, "dir": True}}
        self.assertIsNone(F.drop_unverified_target(job))
        self.assertTrue(os.path.exists(os.path.join(self.b, "photos", "part.jpg")))
        with F.DB_LOCK:
            row = F.DB.execute("SELECT action, path, result FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row, ("trash", "photos", "failed"))

    def test_a_queued_job_cancelled_is_audited(self):
        F.JOBS[994] = {"id": 994, "user": "t", "op": "copy", "state": "queued", "created": 0, "bytes": 0, "total": 0,
                       "spec": {"src": {"s": "a", "p": "q"}, "dst": {"s": "b", "p": ""}, "dir": True}}
        try:
            code, _, rows = self.ask("POST", "/cancel", json.dumps({"id": 994}))
            self.assertEqual((code, rows), (200, [("copy", "cancelled")]))
            self.assertEqual(F.JOBS[994]["state"], "cancelled")
        finally:
            F.JOBS.pop(994, None)
            F.CANCEL.discard(994)

    def test_an_upload_that_fails_after_trashing_is_audited(self):
        write(os.path.join(self.a, "up", "f.txt"), "old")
        old = F.same_storage_rename

        def gone(s, src, dst, is_dir):
            if posixpath.basename(src).startswith(".fh-upload"):
                raise FileNotFoundError("directory not found")
            return old(s, src, dst, is_dir)
        F.same_storage_rename = gone
        try:
            code, _, rows = self.ask("PUT", "/upload?s=a&p=up&name=f.txt&overwrite=1", b"new")
        finally:
            F.same_storage_rename = old
        self.assertEqual(code, 502)
        self.assertEqual(rows, [("trash", "ok"), ("upload", "failed")])

    def test_a_merge_never_writes_through_a_link_in_the_target(self):
        """b:m/conf links to a folder outside: the copy of a:m/conf/config must not land there (code-review)."""
        outside = tempfile.mkdtemp(dir=self.tmp)
        write(os.path.join(self.a, "m", "conf", "config"), "new")
        write(os.path.join(self.a, "m", "x.md"), "x")
        write(os.path.join(self.b, "m", "old.md"), "o")
        os.symlink(outside, os.path.join(self.b, "m", "conf"))
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "m"}], "dst": {"s": "b", "p": ""}, "overwrite": True}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(os.listdir(outside), [])
        self.assertEqual(read(os.path.join(self.b, "m", "x.md")), "x")
        self.assertEqual(job["left_out"], 1)

    def test_names_that_could_not_come_back_are_not_deleted(self):
        write(os.path.join(self.a, "n", "env.d"), "a file")
        os.makedirs(os.path.join(self.a, "n", "kubeconfig-templates"))
        for p in ["n/env.d", "n/kubeconfig-templates"]:
            code, body, rows = self.ask("POST", "/trash", json.dumps({"items": [{"s": "a", "p": p}]}))
            self.assertEqual((code, rows), (403, [("trash", "refused")]), p)
            self.assertIn("请先改名", body)
        self.assertEqual(sorted(os.listdir(os.path.join(self.a, "n"))), ["env.d", "kubeconfig-templates"])

    def test_a_worker_outlives_a_failing_audit(self):
        old = F.audit

        def broken(*a, **k):
            raise sqlite3.OperationalError("database or disk is full")
        F.audit = broken
        try:
            ids = []
            for i in range(3):
                write(os.path.join(self.a, f"w{i}", "a.md"), "x")
                ids += F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": f"w{i}"}], "dst": {"s": "b", "p": ""}})
            for job in self.wait(ids):
                self.assertEqual(job["state"], "done", job.get("error"))
        finally:
            F.audit = old
        write(os.path.join(self.a, "w9", "a.md"), "x")
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "w9"}], "dst": {"s": "b", "p": ""}}))
        self.assertEqual(job["state"], "done")

    def test_uncounted_and_trash_spellings(self):
        self.assertIn("没有统计完", F.left_out_note({"op": "move", "left_out": None, "left_out_min": True}))
        self.assertIsNone(F.left_out_note({"op": "move", "left_out": 0, "left_out_min": False}))
        self.assertTrue(F.in_trash(".Trash/20261210-000000-abcdef/x"))  # APFS: the same folder

    def test_a_cancel_moves_its_copy_to_the_trash(self):
        write(os.path.join(self.a, "c2", "f.bin"), "data")
        write(os.path.join(self.b, "c2", "f.bin"), "data")  # what the cancelled copy had written
        write(os.path.join(self.b, "c2", "theirs.md"), "mine")  # ... and what someone put there meanwhile
        job = {"id": 988, "user": "t", "created_target": True, "spec": {"src": {"s": "a", "p": "c2"}, "dst": {"s": "b", "p": ""}, "dir": True}}
        self.assertEqual(F.drop_unverified_target(job), "trash")  # never deleted: nothing tells the two apart
        got = self.tree(self.b)
        self.assertTrue(all(p.startswith(".trash/") for p in got), got)
        self.assertTrue(any(p.endswith("c2/theirs.md") for p in got))
        with F.DB_LOCK:
            self.assertEqual(F.DB.execute("SELECT action, path, result FROM audit ORDER BY id DESC LIMIT 1").fetchone(), ("trash", "c2", "ok"))
        self.assertIs(F.drop_unverified_target(job), False)  # nothing left to move
        F.STORAGES["b"]["root"] = os.path.join(self.b, "gone")
        try:
            self.assertIs(F.drop_unverified_target(job), False)  # target folder removed meanwhile: nothing, not "still there"
        finally:
            F.STORAGES["b"]["root"] = self.b

    def test_an_overwrite_backs_up_only_into_a_real_trash(self):
        outside = tempfile.mkdtemp(dir=self.tmp)
        os.symlink(outside, os.path.join(self.b, ".trash"))
        write(os.path.join(self.a, "doc.txt"), "new")
        write(os.path.join(self.b, "doc.txt"), "old")
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "doc.txt"}], "dst": {"s": "b", "p": ""},
                                                "overwrite": True}))
        self.assertEqual(job["state"], "failed")
        self.assertEqual(os.listdir(outside), [])  # nothing written through the link
        with open(os.path.join(self.b, "doc.txt")) as fh:
            self.assertEqual(fh.read(), "old")

    def test_rows_past_the_cap_are_counted(self):
        old = F.write_audit

        def full(*a, **k):
            raise sqlite3.OperationalError("database or disk is full")
        F.write_audit = full
        try:
            for i in range(1003):
                F.audit("t", "read", "a", f"cap{i}", "ok")
            self.assertEqual((len(F.UNSAVED["audit"]), F.UNSAVED["dropped"]), (1000, 3))
            F.flush_unsaved()  # still full: the count stays a count
            self.assertEqual((len(F.UNSAVED["audit"]), F.UNSAVED["dropped"]), (1000, 3))
        finally:
            F.write_audit = old
        F.flush_unsaved()
        self.assertEqual((F.UNSAVED["audit"], F.UNSAVED["dropped"]), ([], 0))
        with F.DB_LOCK:
            self.assertEqual(F.DB.execute("SELECT detail FROM audit ORDER BY id DESC LIMIT 1").fetchone()[0],
                             "3 条操作记录只在 pod 日志里（数据库当时写不进去）")
        job = {"id": 0, "backup": ".trash/nothing-here", "spec": {"dst": {"s": "b", "p": ""}}}
        self.assertFalse(F.backup_there(job))  # the note names only a folder that is there
        os.makedirs(os.path.join(self.b, ".trash", "nothing-here"))
        self.assertTrue(F.backup_there(job))

    def test_flushes_at_once_write_each_row_once(self):
        F.UNSAVED["audit"].append((1, "t", "copy", "a", "flushed", None, None, "ok", None))
        threads = [threading.Thread(target=F.flush_unsaved) for _ in range(4)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        with F.DB_LOCK:
            self.assertEqual(F.DB.execute("SELECT COUNT(*) FROM audit WHERE path='flushed'").fetchone()[0], 1)

    def test_a_job_whose_start_cannot_be_saved_fails(self):
        old = F.save_job

        def full(job):
            raise sqlite3.OperationalError("database or disk is full")
        F.JOBS[989] = {"id": 989, "user": "t", "op": "copy", "state": "queued", "created": 0, "bytes": 0, "total": 0,
                       "spec": {"src": {"s": "a", "p": "q"}, "dst": {"s": "b", "p": ""}, "dir": True}}
        F.save_job = full
        try:
            F.run_job(989)
            self.assertEqual(F.JOBS[989]["state"], "failed")  # not "running" forever, holding its paths
            self.assertNotIn(("w", "b", "q"), F.busy_targets())
            with F.DB_LOCK:
                self.assertEqual(F.DB.execute("SELECT path, result FROM audit ORDER BY id DESC LIMIT 1").fetchone(), ("q", "failed"))
            self.assertNotIn(989, F.CANCEL)  # (cleared on every way out)
        finally:
            F.save_job = old
            F.flush_unsaved()
            F.JOBS.pop(989, None)

    def test_busy_refusals_name_the_busy_item(self):
        js = {"Content-Type": "application/json"}
        write(os.path.join(self.a, "busy", "a.md"), "x")
        write(os.path.join(self.a, "other.md"), "x")
        F.JOBS[992] = {"id": 992, "op": "copy", "state": "running", "spec": {"src": {"s": "a", "p": "busy"}, "dst": {"s": "b", "p": "d"}}}
        try:
            with self.assertRaises(F.Refused):  # a copy's source is read: a write there waits (held as "w")
                with F.holding([(F.STORAGES["a"], "busy/a.md")]):
                    pass
            F.JOBS[992]["op"] = "move"
            code, out = self.call("POST", "/trash", json.dumps({"items": [{"s": "a", "p": "busy"}, {"s": "a", "p": "other.md"}]}), js)
            self.assertEqual(code, 403, out)
            self.assertTrue(os.path.exists(os.path.join(self.a, "other.md")))  # nothing moved
            with F.DB_LOCK:
                self.assertEqual(F.DB.execute("SELECT path, result FROM audit ORDER BY id DESC LIMIT 1").fetchone(), ("busy", "refused"))
        finally:
            F.JOBS.pop(992, None)

    def test_request_errors_show_no_host_path(self):
        js = {"Content-Type": "application/json"}
        old = F.do_mkdir
        try:
            F.do_mkdir = lambda s, rel: (_ for _ in ()).throw(FileExistsError(17, "File exists", os.path.join(s["root"], rel)))
            code, out = self.call("POST", "/mkdir", json.dumps({"s": "a", "p": "", "name": "n3"}), js)
            self.assertEqual(code, 409, out)  # made meanwhile: a conflict
            F.do_mkdir = lambda s, rel: (_ for _ in ()).throw(OSError(5, "I/O error", os.path.join(s["root"], rel)))
            code, out = self.call("POST", "/mkdir", json.dumps({"s": "a", "p": "", "name": "n4"}), js)
            self.assertEqual(code, 502, out)
            self.assertNotIn(self.a, json.dumps(out, ensure_ascii=False))
        finally:
            F.do_mkdir = old

    def test_a_read_only_database_does_not_stop_the_start(self):
        path = os.path.join(self.tmp, f"ro-{time.time_ns()}.db")
        old_db, old_q = F.DB, F.QUEUE
        F.open_db(path)
        F.DB.execute("INSERT INTO jobs(id,created,user,op,spec,state,phase,bytes,total) VALUES(5001,CAST(strftime('%s','now') AS INTEGER),'t','copy',?,'queued',NULL,0,0)",
                     (json.dumps({"src": {"s": "a", "p": "q"}, "dst": {"s": "b", "p": ""}, "dir": True}),))
        F.DB.execute("INSERT INTO jobs(id,created,user,op,spec,state,phase,bytes,total) VALUES(5002,CAST(strftime('%s','now') AS INTEGER),'t','copy',?,'running','count',0,0)",
                     (json.dumps({"src": {"s": "a", "p": "r"}, "dst": {"s": "b", "p": ""}, "dir": True}),))
        F.DB.close()
        F.DB = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False, isolation_level=None)
        F.QUEUE = queue.Queue()
        try:
            F.load_jobs()  # writes fail: kept for later, and filehub starts
            self.assertEqual(sorted(F.QUEUE.queue), [5001, 5002])
            self.assertEqual(F.JOBS[5001]["state"], "queued")
        finally:
            F.DB.close()
            F.DB, F.QUEUE = old_db, old_q
            for j in (5001, 5002):
                F.JOBS.pop(j, None)
            with F.UNSAVED_LOCK:
                F.UNSAVED["jobs"].clear()
                F.UNSAVED["audit"].clear()

    def test_malformed_requests_are_400(self):
        js = {"Content-Type": "application/json"}
        self.assertEqual(self.call("GET", "/audit?before=%C2%B2")[0], 200)
        code, _ = self.call("POST", "/transfer", json.dumps({"op": "copy", "dst": "proj", "items": [{"s": "a", "p": "x"}]}), js)
        self.assertEqual(code, 400)

    def test_an_upload_holds_its_path(self):
        old, seen = F.upload, []

        def probe(s, rel, *a, **k):
            seen.append(F.busy_at(F.busy_targets(), s["id"], F.bkey(s["id"], rel)))
            return None
        F.upload = probe
        try:
            self.assertEqual(self.call("PUT", "/upload?s=a&p=&name=held.txt", b"x")[0], 200)
        finally:
            F.upload = old
        self.assertEqual(seen, [True])
        self.assertEqual(F.HELD, {})

    def test_a_job_cancelled_while_queued_never_starts(self):
        ran = []
        old = F.run_transfer
        F.run_transfer = lambda job: ran.append(job["id"])
        F.JOBS[993] = {"id": 993, "user": "t", "op": "copy", "state": "queued", "created": 0, "bytes": 0, "total": 0,
                       "spec": {"src": {"s": "a", "p": "q"}, "dst": {"s": "b", "p": ""}, "dir": True}}
        F.JOBS[992] = dict(F.JOBS[993], id=992, state="running")
        try:
            self.assertEqual(self.ask("POST", "/cancel", json.dumps({"id": 993}))[0], 200)
            F.run_job(993)
            self.assertEqual((ran, F.JOBS[993]["state"]), ([], "cancelled"))
            self.assertEqual(self.ask("POST", "/cancel", json.dumps({"id": 992}))[0], 200)
            self.assertIn(992, F.CANCEL)  # a running job stops at its next check
        finally:
            F.run_transfer = old
            for j in (992, 993):
                F.JOBS.pop(j, None)
                F.CANCEL.discard(j)

    def test_a_worker_outlives_a_failing_job(self):
        old, hits = F.run_job, []

        def boom(jid):
            if jid >= 10 ** 9:
                hits.append(jid)
                raise RuntimeError("boom")
            return old(jid)
        F.run_job = boom
        try:
            for i in range(2 * F.JOB_SLOTS):
                F.QUEUE.put(10 ** 9 + i)
            for _ in range(100):
                if len(hits) == 2 * F.JOB_SLOTS:
                    break
                time.sleep(0.05)
            write(os.path.join(self.a, "wf", "a.md"), "x")
            [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "wf"}], "dst": {"s": "b", "p": ""}}))
            self.assertEqual(job["state"], "done")
        finally:
            F.run_job = old

    def test_unsaved_rows_are_written_later(self):
        old = F.save_job, F.write_audit

        def full(*a, **k):
            raise sqlite3.OperationalError("database or disk is full")
        F.save_job, F.write_audit = full, full
        try:
            job = {"id": 990, "state": "cancelled", "spec": {}}
            F.save_final(job)
            F.audit("t", "copy", "a", "q1", "cancelled")  # never raises: kept, with its time
            F.audit("t", "copy", "a", "q2", "cancelled")
            F.flush_unsaved()  # still full: both back, in order
            F.write_audit = old[1]
            F.audit("t", "copy", "a", "q3", "ok")  # the database takes rows again
        finally:
            F.save_job, F.write_audit = old
        self.assertIn(990, F.UNSAVED["jobs"])
        kept_at = F.UNSAVED["audit"][0][0]
        F.flush_unsaved()
        self.assertEqual(F.UNSAVED, {"jobs": {}, "audit": [], "dropped": 0})
        with F.DB_LOCK:
            rows = F.DB.execute("SELECT path, at FROM audit WHERE path IN ('q1','q2','q3') ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in rows], ["q3", "q1", "q2"])
        self.assertEqual(rows[1][1], kept_at)  # the time it happened, not the time it was written
        sp = {"src": {"s": "a", "p": "x"}, "dst": {"s": "b", "p": ""}}
        self.assertEqual(F.without_roots(f"mkdir {self.b}/proj/x: not a directory", sp), "mkdir proj/x: not a directory")

    def test_entries_named_like_the_other_kind_stay_out_of_folder_copies(self):
        """A merge answers the same whether the target hides such a name or not (Fable 2026-12-10)."""
        got = []
        for hidden in (False, True):
            src, dst = f"p{int(hidden)}", f"d{int(hidden)}"
            write(os.path.join(self.a, src, "proj", "github_id_rsa", "notes.md"), "x")
            write(os.path.join(self.a, src, "proj", "kubeconfigs"), "x")
            write(os.path.join(self.a, src, "proj", "fish_history", "a.md"), "x")  # visible, named like a hidden file
            write(os.path.join(self.a, src, "proj", "ok.md"), "x")
            os.makedirs(os.path.join(self.b, dst, "proj"))
            if hidden:
                write(os.path.join(self.b, dst, "proj", "github_id_rsa"), "key")
                write(os.path.join(self.b, dst, "proj", "kubeconfigs", "prod.yaml"), "k")
                write(os.path.join(self.b, dst, "proj", "fish_history"), "h")
            [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": f"{src}/proj"}], "dst": {"s": "b", "p": dst},
                                                    "overwrite": True}))
            got.append((job["state"], job.get("error"), job.get("left_out")))
        self.assertEqual(got, [("done", None, 3)] * 2)

    def test_a_finished_count_clears_the_restart_mark(self):
        write(os.path.join(self.a, "c", "a.md"), "1")
        os.makedirs(os.path.join(self.b, "cc"))
        [jid] = F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "c"}], "dst": {"s": "b", "p": "cc"}})
        self.wait([jid])
        job = {"id": jid, "op": "copy", "user": "t", "state": "running", "spec": {"src": {"s": "a", "p": "c"}, "dst": {"s": "b", "p": "cc"}, "dir": True,
                                                              "overwrite": True, "count_restarts": 1}}
        with F.DB_LOCK:
            F.DB.execute("UPDATE jobs SET spec=? WHERE id=?", (json.dumps(job["spec"]), jid))
        F.run_transfer(job)
        self.assertNotIn("count_restarts", job["spec"])
        with F.DB_LOCK:
            self.assertNotIn("count_restarts", F.DB.execute("SELECT spec FROM jobs WHERE id=?", (jid,)).fetchone()[0])

    def test_a_cancel_while_counting_deletes_nothing(self):
        """The target is this job's only once its copy starts: one made meanwhile by someone else stays."""
        write(os.path.join(self.a, "photos", "a.jpg"), "1")
        old = F.tighten_filter

        def counting(job, *a, **k):
            write(os.path.join(self.b, "photos", "theirs.jpg"), "2")  # another job's copy appears
            raise F.Cancelled
        F.tighten_filter = counting
        try:
            job = {"id": 998, "op": "copy", "user": "t", "spec": {"src": {"s": "a", "p": "photos"}, "dst": {"s": "b", "p": ""}, "dir": True}}
            with self.assertRaises(F.Cancelled):
                F.run_transfer(job)
            self.assertFalse(F.drop_unverified_target(job))
            self.assertTrue(os.path.exists(os.path.join(self.b, "photos", "theirs.jpg")))
        finally:
            F.tighten_filter = old

    def test_a_queued_job_checks_its_source_again(self):
        """A job is judged again when it runs (the rules may have changed while it waited), with its kind."""
        write(os.path.join(self.a, "x", "zsh_history"), "h")
        os.makedirs(os.path.join(self.a, "x", ".env", "lib"))
        for p, d in [("x/zsh_history", False), ("x/.env", True)]:
            job = {"id": 999, "op": "copy", "user": "t", "spec": {"src": {"s": "a", "p": p}, "dst": {"s": "b", "p": ""}, "dir": d}}
            with self.assertRaises(F.Blocked, msg=p):
                F.run_transfer(job)

    def test_copy_dir_skips_credentials(self):
        write(os.path.join(self.a, "proj", "readme.md"), "hi")
        write(os.path.join(self.a, "proj", "sub", "data.csv"), "1,2")
        write(os.path.join(self.a, "proj", ".git", "config"), "secret")
        write(os.path.join(self.a, "proj", "sub", ".ENV"), "TOKEN=1")
        write(os.path.join(self.a, "proj", "sub", ".SSH", "id_rsa"), "k")
        write(os.path.join(self.a, "proj", "certs", "server.pem"), "k")
        os.makedirs(os.path.join(self.a, "proj", "empty"))
        os.symlink("/etc", os.path.join(self.a, "proj", "etc-link"))
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "proj"}], "dst": {"s": "b", "p": ""}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(os.path.join(self.b, "proj")), ["readme.md", "sub/data.csv"])
        self.assertEqual(job["left_out"], 4)  # .git/config, .ENV, id_rsa, server.pem: the job says so
        self.assertEqual(next(j for j in F.jobs_view() if j["id"] == job["id"])["left_out"], 4)  # and the page gets it
        self.assertIn("4 项没有复制", F.audit_view()[0]["detail"])
        self.assertTrue(os.path.isdir(os.path.join(self.b, "proj", "empty")))
        self.assertTrue(os.path.exists(os.path.join(self.a, "proj", "readme.md")))  # a copy keeps the source

    def test_dir_overwrite_keeps_path_in_trash(self):
        write(os.path.join(self.a, "proj", "sub", "f.txt"), "new")
        write(os.path.join(self.b, "proj", "sub", "f.txt"), "old")
        os.utime(os.path.join(self.b, "proj", "sub", "f.txt"), (1e9, 1e9))  # Linux mtimes are tick-coarse: make them differ
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "proj"}], "dst": {"s": "b", "p": ""},
                                                "overwrite": True}))
        self.assertEqual(job["state"], "done", job.get("error"))
        trashed = [p for p in self.tree(self.b) if p.startswith(".trash/")]
        self.assertEqual(len(trashed), 1)
        self.assertTrue(trashed[0].endswith("/proj/sub/f.txt"), trashed)  # the folder name is kept

    def test_copy_keeps_model_files_drops_tokens(self):
        """The rclone filter matches blocked(): model files copy, token files and password-manager folders do not."""
        for f in ["m/tokenizer.json", "m/special_tokens_map.json", "m/added_tokens.json", "m/oauth_tokens.json",
                  "m/gcloud-key.json", "m/.envrc.local", "m/notes.md", "m/1Password/x.json", "m/.ssh/tokenizer.json",
                  "m/tokenized/train.json", "m/api-keys/README", "m/my.env.d/a.txt"]:  # api-keys/: a credential folder
            write(os.path.join(self.a, f), "x")
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "m"}], "dst": {"s": "b", "p": ""}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        # A folder named like a blocked file hides what it holds, as blocked() does (2026-12-09, Fable: ".envs/",
        # "kubeconfig/", "cookies/" held what their names say).
        self.assertTrue(F.blocked("m/my.env.d/a.txt"))
        self.assertEqual(self.tree(os.path.join(self.b, "m")), ["added_tokens.json", "notes.md",
                                                                 "special_tokens_map.json", "tokenized/train.json", "tokenizer.json"])

    def test_filter_agrees_with_blocked(self):
        """rclone's filter and blocked() decide alike, file by file, for a mixed tree."""
        names = ["Library/Containers/com.apple.Passwords/Data/x.db", "Library/Containers/com.apple.TextEdit/Data/x.rtf",
                 "Library/Containers/com.apple.CryptoTokenKit.ctkd/a.plist", "Passwords.xlsx", "recovery_codes.txt", "seed.txt",
                 "wallet.dat", "notes/passwords-policy.md", "src/token_utils.py", "x/apiKey", "x/MacKeyboard", "x/PrivateKey.json",
                 "models/tokenizer.json", "models/special_tokens_map.json", "nlp/tokenized/train.json", "secrets_backup/notes.md",
                 "Secretary/x.txt", "photos/seedling.jpg", "a/b/.ssh/tokenizer.json", "c/.envrc.local", "c/oauth_tokens.json",
                 "c/token(1)", "c/readme.txt", "1Password/x.json", "d/github_token_old", "x/secret/notes.md",
                 "x/my_token/a.md", "x/token/a.txt", "a/Enpass/x.json", "a/openpass/x.json", "Movies/Secret Garden/a.mkv",
                 "Music/Key Tracks/a.mp3", "e/tokenized/t.json", "e/Secretary/s.txt", "f/com.apple.Passwords/x.db",
                 "f/com.apple.TextEdit/x.rtf", "g/apiKeys/a.md", "g/MacKeyboard/a.md", "h/ssh_keyfile.json", "h/aws_keypair.txt",
                 "h/license_keys2.json", "h/master_keyring.json", "h/keyboard.json", "h/monkey.txt",
                 ".kube.bak/config", ".docker copy/config.json", "p/.ssh.tar.gz", ".config/gh (1)/hosts.yml", "i/auth 副本.json",
                 "i/auth.json.rar", "i/auth.json.", "i/server.pem ", "i/auth.json\u2800", "i/auth.sync-conflict-20261210-101010-abcdefg.json",
                 ".github/ci.yml", "repo.git/HEAD", "Vault copy/a.md", "i/meeting 副本.md"]
        for n in names:
            write(os.path.join(self.a, "t", n), "x")
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "t"}], "dst": {"s": "b", "p": ""}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(os.path.join(self.b, "t")), sorted(n for n in names if not F.blocked("t/" + n)))

    def test_copy_out_of_a_skill_folder(self):
        """A skill folder copies out without credential files, nor the logs and MCP/settings files an agent
        could leave there, exactly as blocked() decides on a home."""
        F.STORAGES["a"]["home"] = True
        names = ["SKILL.md", "scripts/run.py", "scripts/run.sh", "references/api.md", ".mcp.json", "settings.local.json",
                 "logs/s.jsonl", ".env", "api_token.txt", "api_token.sh", "data/notes.json", "data/browser_state/state.json",
                 "cookies.txt", "vocab.json", "profile/Local State", "assets/logo.png"]
        for n in names:
            write(os.path.join(self.a, ".claude", "skills", "x", n), "x")
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": ".claude/skills/x"}], "dst": {"s": "b", "p": ""}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        got = self.tree(os.path.join(self.b, "x"))
        self.assertEqual(got, sorted(n for n in names if not F.blocked(".claude/skills/x/" + n, home=True)))
        self.assertEqual(got, ["SKILL.md", "assets/logo.png", "references/api.md", "scripts/run.py", "scripts/run.sh"])

    def test_copy_of_a_folder_named_like_a_blocked_prefix(self):
        """QA 2026-12-09: copying ".config" by itself carried "gh/hosts.yml" (rclone's paths start below the
        folder, so the rule ".config/gh" never matched). Now the copy matches blocked() file by file."""
        os.makedirs(os.path.join(self.b, "backup"))
        for src, names in ((".config", ["gh/hosts.yml", "GCloud/creds.db", "foo/a.txt", "x/gh/keep.txt"]),
                           (".local", ["share/keyrings/login.keyring", "share/applications/a.desktop"]),
                           ("AppData/Roaming/Microsoft", ["Credentials/abc", "Word/doc.txt"])):
            for n in names:
                write(os.path.join(self.a, src, n), "x")
            [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": src}], "dst": {"s": "b", "p": "backup"}}))
            self.assertEqual(job["state"], "done", job.get("error"))
            got = self.tree(os.path.join(self.b, "backup", posixpath.basename(src)))
            self.assertEqual(got, sorted(n for n in names if not F.blocked(f"{src}/{n}")), src)
        self.assertNotIn("gh/hosts.yml", self.tree(os.path.join(self.b, "backup", ".config")))

    def test_copy_of_a_folder_holding_skills(self):
        """claude-config and .agents cannot be copied as such (that would create them again: write-blocked); a
        folder holding them leaves them out; copying a skill folder itself, under any spelling, only carries
        docs, code and media files (as blocked() shows). Into a storage that runs agents (on the NAS they go
        along: test_agent_folders_go_along_into_the_nas_only)."""
        F.STORAGES["b"]["kind"] = "host"
        self.addCleanup(F.STORAGES["b"].__setitem__, "kind", "data")
        os.makedirs(os.path.join(self.b, "backup"))
        for n in ["claude-config/skills/x/SKILL.md", "claude-config/skills/x/state.json", "claude-config/agents/a.md",
                  ".agents/skills/x/SKILL.md", ".agents/notes.md", "notes.md", "agent-skills/install.py",
                  "agent-skills/skills/z/SKILL.md", ".cache/agent-skills/vendor/v@1/SKILL.md", ".cache/agent-skills/vendor/v@1/state.json",
                  ".agents.bak/skills/x/SKILL.md", "agent-skills copy/install.py", "claude-config (1)/README.md"]:
            write(os.path.join(self.a, "home", n), "x")
        for src in ("home/claude-config", "home/.agents", "home/agent-skills", "home/.cache/agent-skills", "home/.agents.bak",
                    "home/agent-skills copy"):
            with self.assertRaises(F.WriteBlocked, msg=src):
                F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": src}], "dst": {"s": "b", "p": "backup"}})
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "home"}], "dst": {"s": "b", "p": "backup"}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(os.path.join(self.b, "backup", "home")), ["notes.md"])
        write(os.path.join(self.a, "home2", ".cache", "agent-skills", "vendor", "v@1", "SKILL.md"), "x")
        write(os.path.join(self.a, "home2", "agent-skills", "install.py"), "x")
        write(os.path.join(self.a, "home2", ".cache", "pip", "x.txt"), "x")
        for op in ("copy", "move"):  # ~/.cache does not go anywhere with the vendor cache in it (code-review 2026-12-11)
            with self.assertRaises(F.WriteBlocked):
                F.plan_transfer("t", {"op": op, "items": [{"s": "a", "p": "home2/.cache"}], "dst": {"s": "b", "p": "backup"}})
        with self.assertRaises(F.WriteBlocked):
            F.rename({"s": "a", "p": "home2/.cache", "name": ".cache-old"})
        with self.assertRaises(F.WriteBlocked) as c:
            F.rename({"s": "a", "p": "home2/agent-skills/install.py", "name": "x.py"})
        self.assertIn("~/agent-skills", str(c.exception))  # the repo, not 上下文: a pull resets edits made there
        # a copy whose name ends in a Unicode blank: its state is hidden, and it cannot be renamed out of the pattern
        write(os.path.join(self.a, "home3", "agent-skills.bak\u3000", "skills", "x", "state.json"), "x")
        self.assertTrue(F.blocked("home3/agent-skills.bak\u3000/skills/x/state.json", False))
        with self.assertRaises(F.WriteBlocked):
            F.rename({"s": "a", "p": "home3/agent-skills.bak\u3000", "name": "plain"})
        write(os.path.join(self.a, "Claude-Config", "Skills", "y", "SKILL.md"), "x")
        write(os.path.join(self.a, "Claude-Config", "Skills", "y", "state.json"), "x")
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "Claude-Config/Skills/y"}], "dst": {"s": "b", "p": "backup"}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(os.path.join(self.b, "backup", "y")), ["SKILL.md"])

    def test_file_reports_write_blocked(self):
        """/file says when filehub refuses writes there, so the reader offers no 编辑 (and the next request on
        the same connection does not inherit it)."""
        F.STORAGES["a"]["kind"] = "host"
        self.addCleanup(F.STORAGES["a"].__setitem__, "kind", "data")
        write(os.path.join(self.a, ".agents", "skills", "x", "SKILL.md"), "# x")
        write(os.path.join(self.a, "notes.md"), "n")
        srv = F.Server(("127.0.0.1", 0), F.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
            got = []
            for p in (".agents/skills/x/SKILL.md", "notes.md"):
                c.request("GET", "/file?" + urllib.parse.urlencode({"s": "a", "p": p}), headers={"X-Filehub-User": "alice"})
                r = c.getresponse()
                r.read()
                got.append((r.status, r.getheader("X-Write-Blocked")))
            c.close()
            self.assertEqual(got, [(200, "1"), (200, None)])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_odd_names_and_folders_named_like_blocked_files_stay_behind(self):
        """Not carried by a copy: names Windows resolves to another one (trailing dot or space, "~1"; ".git."
        would land in .git on NTFS), control characters (rclone shows them as control pictures), and folders
        named like a blocked file (.envs, kubeconfig/, .directory_history/), which blocked() hides as well, and
        names blocked() hides only after NFKC ("ｔｏｋｅｎ.txt", a no-break space), which RE2 does not fold."""
        os.makedirs(os.path.join(self.b, "backup"))
        names = ["WindowsPowerShell./profile.ps1", "WINDOW~1/x.ps1", "WindowsPowerShell /y.ps1", "ctl\nname/a.md",
                 "id_rsa\n", "bell\x07.md", ".envs/.production/.postgres", "kubeconfig/prod.yaml", ".directory_history/u/history",
                 ".env.d/db.conf", "notes.md", "sub/ok.py", "ｔｏｋｅｎ.txt", "API\u00a0Key.txt", "ｓｅｃｒｅｔｓ/x.md",
                 "ｔｏｋｅｎ*[1].txt", "nfkc/kubeconﬁg", "Recipes/Cookies/x.md", "ｔｏｋｅｎ{a,b}.txt", "ｔｏｋｅｎ}}x.txt",
                 "ｔｏｋｅｎ\\y.txt"]
        for n in names:
            write(os.path.join(self.a, "Documents", n), "x")
        for n in [".envs/.production/.postgres", "kubeconfig/prod.yaml", ".directory_history/u/history", ".env.d/db.conf",
                  "ctl\nname/a.md", "ｔｏｋｅｎ.txt", "API\u00a0Key.txt", "ｓｅｃｒｅｔｓ/x.md", "ｔｏｋｅｎ*[1].txt", "nfkc/kubeconﬁg"]:
            self.assertTrue(F.blocked("Documents/" + n), repr(n))
        ordinary = ["app-2026-12-09T10:30:00.log", "foo_1.2-1~22.04_amd64.deb", "photo~2.jpg", "Acme Ltd./x.md",
                    "web/node_modules/cookie/index.js",
                    "a\\b.txt", "..\\..\\Startup\\evil.bat", "prices/AAPL.csv"]
        for n in ordinary:
            write(os.path.join(self.a, "Documents", n), "x")
        # Into a Windows storage the aliases stay behind too; anywhere else they are ordinary names.
        F.STORAGES["b"]["windows"] = True
        try:
            [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "Documents"}], "dst": {"s": "b", "p": "backup"}}))
        finally:
            F.STORAGES["b"].pop("windows")
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(os.path.join(self.b, "backup", "Documents")),
                         ["foo_1.2-1~22.04_amd64.deb", "notes.md", "prices/AAPL.csv", "sub/ok.py",
                          "web/node_modules/cookie/index.js"])
        os.makedirs(os.path.join(self.b, "plain"))
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "Documents"}], "dst": {"s": "b", "p": "plain"}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        got = self.tree(os.path.join(self.b, "plain", "Documents"))
        for n in ordinary + ["WindowsPowerShell./profile.ps1", "WINDOW~1/x.ps1", "WindowsPowerShell /y.ps1"]:
            self.assertIn(n, got)
        self.assertEqual([g for g in got if F.blocked("Documents/" + g)], [])
        self.assertEqual(job["left_out"], 16)  # the 16 hidden names above, a folder once (the Windows aliases go along here)
        for d in ["ｓｅｃｒｅｔｓ", "Recipes/Cookies", ".envs"]:  # hidden folders are not made empty at the target either
            self.assertFalse(os.path.exists(os.path.join(self.b, "plain", "Documents", d)), d)
        self.assertEqual([g for g in got if "\n" in g or "\x07" in g or ".envs" in g or "env.d" in g or "kube" in g or "ookies" in g], [])

    def test_files_named_like_blocked_folders_stay_behind(self):
        """blocked() judges a file's own name by BLOCKED_DIRS too (".config/hub" is hub's token file, a
        worktree's ".git" is a file); copies leave such files out, whether the folder or its parent is copied."""
        os.makedirs(os.path.join(self.b, "backup"))
        for n in [".config/hub", ".config/gh/hosts.yml", ".config/notes.md", "wt/.git", "wt/a.py", "keychains"]:
            write(os.path.join(self.a, "home", n), "x")
        for src, root in (("home/.config", ".config"), ("home", "home")):
            [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": src}], "dst": {"s": "b", "p": "backup"}}))
            self.assertEqual(job["state"], "done", job.get("error"))
            got = self.tree(os.path.join(self.b, "backup", root))
            base = src.rsplit("/", 1)[0] + "/" if "/" in src else ""
            self.assertEqual(got, sorted(r for r in got if not F.blocked(base + root + "/" + r)), src)
            self.assertNotIn("hub", [g.rsplit("/", 1)[-1] for g in got], src)
        self.assertEqual(self.tree(os.path.join(self.b, "backup", "home")), [".config/notes.md", "wt/a.py"])

    def test_checkpoints_are_copied(self):
        """.pth is a PyTorch checkpoint unless it sits in site-packages: a model folder copies whole."""
        write(os.path.join(self.a, "models", "resnet50.pth"), "w")
        write(os.path.join(self.a, "models", "venv", "lib", "site-packages", "evil.pth"), "import os")
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "models"}], "dst": {"s": "b", "p": ""}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(os.path.join(self.b, "models")), ["resnet50.pth"])

    def test_cancel_removes_the_unverified_copy(self):
        """QA: a cancelled copy left a complete but unverified target, and a retry said it exists."""
        write(os.path.join(self.a, "c", "f.bin"), "data")
        write(os.path.join(self.b, "old", "keep.txt"), "mine")
        job = {"id": 555001, "op": "copy", "created_target": True,
               "spec": {"src": {"s": "a", "p": "c"}, "dst": {"s": "b", "p": ""}, "dir": True}}
        os.makedirs(os.path.join(self.b, "c"))
        write(os.path.join(self.b, "c", "f.bin"), "data")  # what the cancelled copy had written
        self.assertTrue(F.drop_unverified_target(job))
        self.assertFalse(os.path.exists(os.path.join(self.b, "c")))
        self.assertTrue(os.path.exists(os.path.join(self.a, "c", "f.bin")))  # source untouched
        job2 = dict(job, created_target=False, spec=dict(job["spec"], src={"s": "a", "p": "old"}))
        os.makedirs(os.path.join(self.a, "old"), exist_ok=True)
        self.assertFalse(F.drop_unverified_target(job2))  # a target that existed before is never deleted
        self.assertTrue(os.path.exists(os.path.join(self.b, "old", "keep.txt")))

    def test_stalled_upload_times_out(self):
        """QA: a sender that stops (socket kept open) used to hold the upload forever."""
        saved, F.UPLOAD_IDLE = F.UPLOAD_IDLE, 1
        try:
            so = socket.create_connection(("127.0.0.1", self.server.server_address[1]))
            so.sendall(b"PUT /upload?s=a&p=&name=stall.bin HTTP/1.1\r\nHost: x\r\nX-Filehub-User: t\r\nContent-Length: 100\r\n\r\n0123456789")
            so.settimeout(10)
            t = time.time()
            got = so.recv(4096)
            so.close()
            self.assertLess(time.time() - t, 8)
            self.assertIn(b" 50", got.split(b"\r\n")[0])  # 502: the upload failed
            self.assertEqual([n for n in os.listdir(self.a) if n.startswith(".fh-upload") or n == "stall.bin"], [])
        finally:
            F.UPLOAD_IDLE = saved

    def test_overwrite_goes_to_trash(self):
        write(os.path.join(self.a, "f.txt"), "new")
        write(os.path.join(self.b, "f.txt"), "old")
        os.utime(os.path.join(self.b, "f.txt"), (1e9, 1e9))  # same size; Linux could give both the same mtime
        with self.assertRaises(F.Conflict):
            F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "f.txt"}], "dst": {"s": "b", "p": ""}})
        [job] = self.wait(F.plan_transfer("t", {"op": "copy", "items": [{"s": "a", "p": "f.txt"}], "dst": {"s": "b", "p": ""},
                                                "overwrite": True}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(read(os.path.join(self.b, "f.txt")), "new")
        trashed = [p for p in self.tree(self.b) if p.startswith(".trash/")]
        self.assertEqual(len(trashed), 1)
        self.assertEqual(read(os.path.join(self.b, trashed[0])), "old")

    def test_move_across_storages_leaves_credentials(self):
        write(os.path.join(self.a, "m", "a.txt"), "a")
        write(os.path.join(self.a, "m", "deep", "b.txt"), "b")
        write(os.path.join(self.a, "m", ".aws", "credentials"), "k")
        write(os.path.join(self.a, "solo.txt"), "s")
        ids = F.plan_transfer("t", {"op": "move", "items": [{"s": "a", "p": "m"}, {"s": "a", "p": "solo.txt"}],
                                    "dst": {"s": "b", "p": ""}})
        for job in self.wait(ids):
            self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(self.tree(self.b), ["m/a.txt", "m/deep/b.txt", "solo.txt"])
        self.assertEqual(self.tree(self.a), ["m/.aws/credentials"])  # protected files never leave

    def test_move_within_storage_is_rename(self):
        write(os.path.join(self.a, "x", "big.bin"), "data")
        os.makedirs(os.path.join(self.a, "into"))
        ino = os.stat(os.path.join(self.a, "x", "big.bin")).st_ino
        [job] = self.wait(F.plan_transfer("t", {"op": "move", "items": [{"s": "a", "p": "x"}], "dst": {"s": "a", "p": "into"}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(os.stat(os.path.join(self.a, "into", "x", "big.bin")).st_ino, ino)  # not copied

    def test_move_out_of_trash(self):
        write(os.path.join(self.a, "keep.txt"), "k")
        moved = F.move_to_trash(F.STORAGES["a"], "keep.txt", F.trash_batch())
        [job] = self.wait(F.plan_transfer("t", {"op": "move", "items": [{"s": "a", "p": moved}], "dst": {"s": "a", "p": ""}}))
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(read(os.path.join(self.a, "keep.txt")), "k")

    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        c.request(method, path, body=body, headers={"X-Filehub-User": "tester", **(headers or {})})
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def test_http(self):
        js = {"Content-Type": "application/json"}
        self.assertEqual(self.call("POST", "/mkdir", json.dumps({"s": "a", "p": "", "name": "inbox"}), js)[0], 200)
        code, out = self.call("PUT", "/upload?s=a&p=inbox&name=hello.txt", b"hello")
        self.assertEqual((code, out["path"]), (200, "inbox/hello.txt"))
        code, out = self.call("PUT", "/upload?s=a&p=inbox&name=hello.txt", b"again")
        self.assertEqual((code, out["conflicts"]), (409, ["hello.txt"]))
        self.assertEqual(self.call("PUT", "/upload?s=a&p=&name=.env", b"x")[0], 403)
        code, out = self.call("POST", "/transfer", json.dumps({"op": "copy", "items": [{"s": "a", "p": "inbox"}],
                                                                "dst": {"s": "b", "p": ""}}), js)
        self.assertEqual(code, 200)
        self.wait(out["jobs"])
        self.assertEqual(read(os.path.join(self.b, "inbox", "hello.txt")), "hello")
        code, out = self.call("POST", "/transfer", json.dumps({"op": "copy", "items": [{"s": "a", "p": "inbox"}],
                                                                "dst": {"s": "b", "p": ""}}), js)
        self.assertEqual((code, out["conflicts"]), (409, ["inbox"]))
        # A large upload refused by a name clash still gets its 409 (the body is drained, not reset).
        big = os.urandom(5 << 20)
        code, out = self.call("PUT", "/upload?s=a&p=inbox&name=HELLO.txt", big)
        self.assertEqual((code, out.get("conflicts")), (409, ["hello.txt"]))
        code, out = self.call("POST", "/upload-check", json.dumps({"s": "a", "p": "inbox", "names": ["Hello.TXT", "new.bin"]}), js)
        self.assertEqual((code, out["conflicts"]), (200, ["hello.txt"]))
        self.assertEqual(self.call("POST", "/upload-check", json.dumps({"s": "a", "p": "", "names": [".gitconfig"]}), js)[0], 403)
        self.assertEqual(self.call("POST", "/trash", json.dumps({"items": ["x"]}), js)[0], 400)
        # QA #5: one missing item -> nothing is trashed, and the answer names it
        code, out = self.call("POST", "/trash", json.dumps({"items": [{"s": "a", "p": "inbox/hello.txt"}, {"s": "a", "p": "inbox/nope"}]}), js)
        self.assertEqual((code, out["missing"]), (404, ["inbox/nope"]))
        self.assertIn("nope", out["error"])
        self.assertTrue(os.path.exists(os.path.join(self.a, "inbox", "hello.txt")))
        self.assertEqual(self.call("POST", "/trash", json.dumps({"items": [{"s": "a", "p": "inbox/hello.txt"}]}), js)[0], 200)
        code, out = self.call("GET", "/audit")
        actions = [(e["action"], e["result"]) for e in out["entries"]]
        for want in [("mkdir", "ok"), ("upload", "ok"), ("upload", "blocked"), ("copy", "ok"), ("trash", "ok")]:
            self.assertIn(want, actions)
        self.assertEqual(self.call("GET", "/jobs")[1]["jobs"][0]["state"], "done")


def dechunk(raw):
    """(body, complete) of a chunked HTTP body."""
    out, i = bytearray(), 0
    while True:
        j = raw.find(b"\r\n", i)
        if j < 0:
            return bytes(out), False
        n = int(raw[i:j], 16)
        if n == 0:
            return bytes(out), raw[j:j + 4] == b"\r\n\r\n"
        out += raw[j + 2:j + 2 + n]
        i = j + 4 + n


class ZipDownload(unittest.TestCase):
    """Batch download: what goes into the zip, streaming, and a cut that must not look complete."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = tempfile.TemporaryDirectory()
        r = self.tmp.name
        F.STORAGES.clear()
        F.STORAGES.update({"nas": {"id": "nas", "type": "local", "root": r, "label": "nas · 数据"}})
        F.ZIPS.clear()
        os.makedirs(os.path.join(r, "docs", "sub"))
        os.makedirs(os.path.join(r, "docs", "empty"))
        os.makedirs(os.path.join(r, "docs", ".ssh"))
        for rel, data in [("a.txt", b"hello " * 1000), ("p.jpg", b"\xff\xd8" + os.urandom(5000)), ("docs/sub/笔记.md", "笔记".encode()),
                          ("docs/.hidden", b"h"), ("docs/.env", b"SECRET=1"), ("docs/.ssh/id_ed25519", b"k"), ("docs/server.pem", b"k")]:
            with open(os.path.join(r, rel), "wb") as f:
                f.write(data)
        with open(os.path.join(self.out.name, "outside.txt"), "w") as f:
            f.write("outside")
        os.symlink(self.out.name, os.path.join(r, "docs", "link"))
        os.symlink(os.path.join(self.out.name, "outside.txt"), os.path.join(r, "docs", "l.txt"))

    def tearDown(self):
        self.tmp.cleanup()
        self.out.cleanup()

    def build(self, plan, user="alice"):
        z = F.zip_take(plan["token"], user)
        buf = io.BytesIO()
        sink = F.ZipOut(buf)
        missing = F.write_zip(sink, F.STORAGES[z["sid"]], z["items"])
        sink.finish()
        body, complete = dechunk(buf.getvalue())
        self.assertTrue(complete)
        return zipfile.ZipFile(io.BytesIO(body)), missing

    def test_contents_follow_the_listing(self):
        plan = F.zip_plan("alice", {"s": "nas", "p": "", "names": ["a.txt", "docs", "p.jpg"]})
        self.assertEqual((plan["files"], plan["folders"], plan["name"]), (3, 3, "nas · 数据（3 项）.zip"))
        zf, missing = self.build(plan)
        self.assertEqual(missing, [])
        self.assertEqual(sorted(zf.namelist()), ["a.txt", "docs/", "docs/empty/", "docs/sub/", "docs/sub/笔记.md", "p.jpg"])
        self.assertIsNone(zf.testzip())
        self.assertEqual(zf.read("docs/sub/笔记.md").decode(), "笔记")
        self.assertEqual(zf.getinfo("p.jpg").compress_type, zipfile.ZIP_STORED)
        self.assertEqual(zf.getinfo("a.txt").compress_type, zipfile.ZIP_DEFLATED)
        self.assertTrue(zf.getinfo("docs/sub/笔记.md").flag_bits & 0x800)  # UTF-8 names

    def test_hidden_shows_dotfiles_never_credentials(self):
        plan = F.zip_plan("alice", {"s": "nas", "p": "docs", "names": ["sub", ".hidden"], "hidden": True})
        zf, _ = self.build(plan)
        self.assertEqual(sorted(zf.namelist()), [".hidden", "sub/", "sub/笔记.md"])
        plan = F.zip_plan("alice", {"s": "nas", "p": "", "names": ["docs"], "hidden": True})
        self.assertEqual(plan["name"], "docs.zip")
        names = self.build(plan)[0].namelist()
        self.assertIn("docs/.hidden", names)
        for bad in (".env", ".ssh", "server.pem", "link", "l.txt", "outside"):
            self.assertFalse(any(bad in n for n in names), (bad, names))

    def test_refusals(self):
        for names in ([".env"], ["link"], ["l.txt"], ["../x"], ["nope"], [".hidden"]):
            with self.assertRaises(FileNotFoundError, msg=names):
                F.zip_plan("alice", {"s": "nas", "p": "docs", "names": names})
        for body in ({"s": "nas", "p": "docs", "names": []}, {"s": "nas", "p": "docs", "names": [1]}, {"s": "x", "names": ["a"]}):
            with self.assertRaises(ValueError):
                F.zip_plan("alice", body)
        with self.assertRaises(PermissionError):
            F.zip_plan("alice", {"s": "nas", "p": "docs/.ssh", "names": ["id_ed25519"], "hidden": True})
        with mock.patch.object(F, "ZIP_MAX_FILES", 2):
            with self.assertRaises(F.Refused):
                F.zip_plan("alice", {"s": "nas", "p": "", "names": ["docs"]})

    def test_token_is_the_users_and_expires(self):
        plan = F.zip_plan("alice", {"s": "nas", "p": "", "names": ["a.txt", "p.jpg"]})
        self.assertIsNone(F.zip_take(plan["token"], "bob"))
        self.assertIsNone(F.zip_take("nope", "alice"))
        F.ZIPS[plan["token"]]["at"] -= F.ZIP_TTL + 1
        self.assertIsNone(F.zip_take(plan["token"], "alice"))

    def test_gone_or_relinked_files_are_named_not_followed(self):
        plan = F.zip_plan("alice", {"s": "nas", "p": "", "names": ["a.txt", "docs"]})
        r = self.tmp.name
        os.remove(os.path.join(r, "a.txt"))
        shutil.rmtree(os.path.join(r, "docs", "sub"))
        os.symlink(self.out.name, os.path.join(r, "docs", "sub"))  # a folder swapped for a link after planning
        shutil.copy(os.path.join(self.out.name, "outside.txt"), os.path.join(self.out.name, "笔记.md"))
        zf, missing = self.build(plan)
        self.assertEqual(sorted(missing), ["a.txt", "docs/sub/笔记.md"])
        self.assertIn("docs/sub/笔记.md", zf.read("_缺少的文件.txt").decode())
        self.assertNotIn(b"outside", b"".join(zf.read(n) for n in zf.namelist()))

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_unreadable_files_and_folders_are_named_not_fatal(self):
        r = self.tmp.name
        os.makedirs(os.path.join(r, "docs", "locked"))
        open(os.path.join(r, "docs", "locked", "x.txt"), "w").close()
        os.chmod(os.path.join(r, "docs", "locked"), 0)
        os.chmod(os.path.join(r, "a.txt"), 0)
        try:
            plan = F.zip_plan("alice", {"s": "nas", "p": "", "names": ["a.txt", "docs"]})
            self.assertEqual(plan["unreadable"], 1)
            z = F.zip_take(plan["token"], "alice")
            buf = io.BytesIO()
            sink = F.ZipOut(buf)
            missing = F.write_zip(sink, F.STORAGES["nas"], z["items"], z["unreadable"])
            sink.finish()
            zf = zipfile.ZipFile(io.BytesIO(dechunk(buf.getvalue())[0]))
            self.assertEqual(sorted(missing), ["a.txt", "docs/locked/"])
            note = zf.read("_缺少的文件.txt").decode()
            self.assertIn("没有权限", note)
            self.assertIn("docs/locked/", note)
            self.assertIn("docs/sub/笔记.md", zf.namelist())
        finally:
            os.chmod(os.path.join(r, "docs", "locked"), 0o755)
            os.chmod(os.path.join(r, "a.txt"), 0o644)

    def test_dates_outside_the_zip_range(self):
        os.utime(os.path.join(self.tmp.name, "a.txt"), (0, 7_500_000_000))  # year 2207
        os.utime(os.path.join(self.tmp.name, "p.jpg"), (0, 0))              # 1970
        zf, _ = self.build(F.zip_plan("alice", {"s": "nas", "p": "", "names": ["a.txt", "p.jpg"]}))
        self.assertEqual(zf.getinfo("a.txt").date_time, (2107, 12, 31, 23, 59, 58))
        self.assertEqual(zf.getinfo("p.jpg").date_time[0], 1980)

    def test_small_writes_still_go_out_every_few_seconds(self):
        buf = io.BytesIO()
        sink = F.ZipOut(buf)
        sink.write(b"x")
        self.assertEqual(buf.getvalue(), b"")
        sink.sent -= 10
        sink.write(b"y")
        self.assertEqual(buf.getvalue(), b"2\r\nxy\r\n")

    def test_fifo_is_refused_not_waited_on(self):
        """Opening a FIFO for reading blocks until a writer comes: /file and the zip must refuse it."""
        os.mkfifo(os.path.join(self.tmp.name, "pipe"))
        t = time.monotonic()
        got = []

        def attempt():
            for fn in (lambda: F.open_regular(F.STORAGES["nas"], "pipe"), lambda: F.zip_source(F.STORAGES["nas"], "pipe", {}),
                       lambda: F.file_digest(F.STORAGES["nas"], "pipe")):
                try:
                    fn()
                    got.append("opened")
                except FileNotFoundError:
                    got.append("refused")
        th = threading.Thread(target=attempt, daemon=True)  # a blocking open must fail the test, not hang it
        th.start()
        th.join(3)
        self.assertFalse(th.is_alive(), "opening a FIFO blocked")
        self.assertEqual(got, ["refused"] * 3)
        srv = F.Server(("127.0.0.1", 0), F.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
            c.request("GET", "/file?s=nas&p=pipe", headers={"X-Filehub-User": "alice"})
            r = c.getresponse()
            r.read()
            c.close()
            self.assertEqual(r.status, 404)
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
            c.request("GET", "/file?s=nas&p=a.txt", headers={"X-Filehub-User": "alice", "Range": "bytes=0-4"})
            r = c.getresponse()
            self.assertEqual((r.status, r.read()), (206, b"hello"))  # regular files still served, Range intact
            c.close()
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertLess(time.monotonic() - t, 4)

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_search_only_parent_still_serves_its_files(self):
        """Review: a folder with search but no read permission used to serve its files by path; it still must where
        O_PATH exists (Linux). Without O_PATH (macOS) open_dir needs read, as before this change there."""
        r = self.tmp.name
        os.chmod(os.path.join(r, "docs", "sub"), 0o111)  # search only, also for the owner
        try:
            if getattr(os, "O_PATH", 0):
                with F.open_regular(F.STORAGES["nas"], "docs/sub/笔记.md") as f:
                    self.assertEqual(f.read().decode(), "笔记")
            with self.assertRaises(PermissionError):  # listing it still needs read
                F.zip_plan("alice", {"s": "nas", "p": "docs/sub", "names": ["笔记.md"]})
        finally:
            os.chmod(os.path.join(r, "docs", "sub"), 0o755)

    def test_link_anywhere_on_the_way_is_refused(self):
        for rel in ("docs/link/outside.txt", "docs/l.txt"):
            with self.assertRaises(FileNotFoundError, msg=rel):
                F.open_regular(F.STORAGES["nas"], rel)
        with self.assertRaises(FileNotFoundError):
            F.os.close(F.open_dir(F.STORAGES["nas"], "docs/link"))
        F.os.close(F.open_dir(F.STORAGES["nas"], "docs/sub"))

    def test_zip64_from_the_threshold_still_extracts(self):
        with mock.patch.object(F, "ZIP64_AT", 100):
            zf, _ = self.build(F.zip_plan("alice", {"s": "nas", "p": "", "names": ["a.txt", "p.jpg", "docs"]}))
        self.assertIsNone(zf.testzip())
        self.assertEqual(zf.read("a.txt"), b"hello " * 1000)

    def test_sftp_recheck_lists_again_after_the_ttl(self):
        calls = []
        box = {"id": "box", "type": "sftp", "host": "h", "user": "u", "root": "/home/u"}
        tree = {"": {"docs": True}, "docs": {"a.pdf": False, "b.pdf": False}}

        def entries(s, here, fresh=False):
            calls.append(here)
            return tree[here]
        clock = [1000.0]
        with mock.patch.object(F, "real_entries", entries), mock.patch.object(F.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(F.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"pdf")):
            checked = {}
            F.zip_source(box, "docs/a.pdf", checked)
            F.zip_source(box, "docs/b.pdf", checked)
            self.assertEqual(calls, ["", "docs"])  # one listing per folder while fresh
            clock[0] += F.LISTING_TTL + 1
            F.zip_source(box, "docs/b.pdf", checked)
            self.assertEqual(calls, ["", "docs", "", "docs"])
            tree["docs"] = {"a.pdf": True}  # a.pdf became a folder (or a link: rclone would not list it)
            clock[0] += F.LISTING_TTL + 1
            with self.assertRaises(FileNotFoundError):
                F.zip_source(box, "docs/a.pdf", checked)

    def test_slow_sftp_listings_are_not_repeated_for_every_file(self):
        """Review: a listing slower than LISTING_TTL must not expire before the next file is read."""
        calls, clock = [], [1000.0]
        box = {"id": "box", "type": "sftp", "host": "h", "user": "u", "root": "/home/u"}
        tree = {"": {"big": True}, "big": {f"{i}.bin": False for i in range(5)}}

        def slow(s, here, fresh=False):
            calls.append(here)
            clock[0] += 25  # 25 s per listing
            return tree[here]
        with mock.patch.object(F, "real_entries", slow), mock.patch.object(F.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(F.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"x")):
            checked = {}
            for i in range(5):
                F.zip_source(box, f"big/{i}.bin", checked)
                clock[0] += 1
            self.assertEqual(calls, ["", "big"])
            clock[0] += 3 * 25 + 1  # past three times the listing time: listed again
            F.zip_source(box, "big/0.bin", checked)
            self.assertEqual(calls, ["", "big", "", "big"])

    def test_io_errors_are_not_taken_for_missing(self):
        """Review: only ENOENT/ENOTDIR/ELOOP mean gone; EIO and the like must surface, not drop a folder."""
        import errno
        real = F.os.open

        def eio(name, flags, *a, dir_fd=None, **k):
            if name == "sub":
                raise OSError(errno.EIO, "I/O error")
            return real(name, flags, *a, dir_fd=dir_fd, **k) if dir_fd is not None else real(name, flags, *a, **k)
        with mock.patch.object(F.os, "open", eio):
            with self.assertRaises(OSError) as cm:
                F.zip_plan("alice", {"s": "nas", "p": "", "names": ["docs"]})
            self.assertNotIsInstance(cm.exception, FileNotFoundError)
            with self.assertRaises(OSError) as cm:
                F.open_regular(F.STORAGES["nas"], "docs/sub/笔记.md")
            self.assertNotIsInstance(cm.exception, FileNotFoundError)

    def test_error_midway_does_not_look_complete(self):
        plan = F.zip_plan("alice", {"s": "nas", "p": "", "names": ["a.txt", "p.jpg"]})
        z = F.zip_take(plan["token"], "alice")
        real = F.zip_source

        def flaky(s, rel, checked):
            if rel == "p.jpg":
                raise IOError("sftp dropped")
            return real(s, rel, checked)
        buf = io.BytesIO()
        sink = F.ZipOut(buf)
        with mock.patch.object(F, "zip_source", flaky), self.assertRaises(IOError):
            F.write_zip(sink, F.STORAGES["nas"], z["items"])
        body, complete = dechunk(buf.getvalue())
        self.assertFalse(complete)
        self.assertNotIn(b"PK\x05\x06", body)  # no end of central directory

    def test_http(self):
        """POST /zip plans, GET /zip?t= streams it chunked; another user's token is refused."""
        srv = F.Server(("127.0.0.1", 0), F.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            body = json.dumps({"s": "nas", "p": "", "names": ["a.txt", "docs"]}).encode()
            c.request("POST", "/zip", body, {"Content-Type": "application/json", "X-Filehub-User": "alice"})
            r = c.getresponse()
            plan = json.loads(r.read())
            c.close()
            self.assertEqual((r.status, plan["files"]), (200, 2))
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("GET", f"/zip?t={plan['token']}", headers={"X-Filehub-User": "bob"})
            r = c.getresponse()
            self.assertEqual(r.status, 404)
            r.read()
            c.close()
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("GET", f"/zip?t={plan['token']}", headers={"X-Filehub-User": "alice"})
            r = c.getresponse()
            self.assertEqual((r.status, r.headers["Transfer-Encoding"]), (200, "chunked"))
            self.assertIn("attachment", r.headers["Content-Disposition"])
            zf = zipfile.ZipFile(io.BytesIO(r.read()))
            c.close()
            self.assertEqual(sorted(zf.namelist()), ["a.txt", "docs/", "docs/empty/", "docs/sub/", "docs/sub/笔记.md"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()

