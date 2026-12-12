"""filehub: the 文件 page's file service (homelab develop.md 23.1). Phase 3: browse, preview, download,
and copy, move, rename, mkdir, upload and delete-to-trash.

Storages come from FILEHUB_STORAGES (JSON, a ConfigMap): TrueNAS datasets mounted into the pod over
NFS ("local") and the machines' home and data directories over SFTP ("sftp", through `rclone rcd`
running next to this process on 127.0.0.1). A storage is writable only when its config says
"readonly": false; app volumes ("kind": "app": Immich, Paperless) are read-only whatever the config
says, and their NFS mounts are read-only too. Storages with "via": "tailscale" (the MacBook) are only
offered when FILEHUB_TS_SOCKS names the Tailscale sidecar's SOCKS5 proxy.

Every request is checked here before anything is read or written:
  - the storage id must be configured, and the path is normalised inside the storage root (no "..");
  - credential paths are blocked anywhere in the tree (BLOCKED_DIRS / BLOCKED_FILES): they are not
    listed and cannot be read, written, renamed or created, even if asked for by name. Copies of a
    directory exclude them (rclone filter, any depth), so they never leave their machine. The SFTP key
    can technically reach the whole home, so this check is the boundary for those paths;
  - no path may pass through a symlink at any depth (check_no_links: lstat per component locally; over
    SFTP each component must be a real entry of its parent's listing, which rclone builds without links);
  - Windows tricks (trailing dots/spaces, ADS ":", 8.3 "~1" names) are refused;
  - dotfiles are hidden unless ?hidden=1. The per-storage trash is `.trash` (hidden).
Only the dashboard backend may call this service (NetworkPolicy and Istio AuthorizationPolicy); it has
already checked the Authentik login and admin group, and passes the user in X-Filehub-User.

Writes:
  - copy/move run as queued jobs (two at a time) through rclone: checksummed (hashes where both sides
    have them, otherwise a byte-for-byte compare after the copy), and resumable (a job interrupted by a
    restart is queued again and rclone skips what is already there). A move copies, verifies, and only
    then removes the source. Within one storage, move is a plain rename.
  - nothing is overwritten unless the request says overwrite (the UI asks first); what an overwrite
    replaces goes to the trash.
  - delete moves into <storage>/.trash/<UTC yyyymmdd-hhmmss>-<hex>/<original path>; batches older than
    30 days are purged by a background thread. Only batches named like that are ever purged.
  - every write, download and refused request goes to the audit log (SQLite on the state volume).

  GET  /storages                        configured storages, online state, free space, writable
  GET  /list?s=<id>&p=<path>[&hidden=1]  one directory
  GET  /file?s=<id>&p=<path>[&dl=1]      file content (Range supported), as a download with dl=1
  POST /zip      {s, p, names, hidden}  batch download: plan a zip of these entries of folder p -> {token, ...}
  GET  /zip?t=<token>                  the zip itself, streamed as it is built (zip_plan, send_zip)
  GET  /jobs                            recent jobs;  GET /events  the same as server-sent events
  GET  /audit?[before=<id>]             audit log, newest first, 200 at a time
  POST /mkdir    {s, p, name}            POST /rename {s, p, name}
  POST /trash    {items: [{s, p}]}       POST /transfer {op: copy|move, items: [{s, p}], dst: {s, p}, overwrite}
  POST /cancel   {id}
  PUT  /upload?s=<id>&p=<dir>&name=<name>[&overwrite=1][&if_match=<version>]   raw body, Content-Length required

/file sends the file's version as its ETag (file_version: mtime and size). An upload with if_match is
refused with 409 {stale: true} and nothing written when the file it would replace is no longer at that
version (changed, deleted or replaced since it was read): the 文件 page's note editor uses this so a save
never clobbers an edit made meanwhile in Obsidian, by Syncthing or by an agent.
"""
import concurrent.futures
import contextlib
import datetime
import errno
import functools
import hashlib
import itertools
import http.client
import http.server
import json
import mimetypes
import os
import posixpath
import queue
import re
import secrets
import shutil
import socketserver
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import filehub_index as FX
import passkey_store

PORT = int(os.environ.get("PORT", "8090"))
RCLONE = os.environ.get("RCLONE", "/usr/local/bin/rclone")
RC_PORT = int(os.environ.get("FILEHUB_RC_PORT", "5572"))
RC = f"http://127.0.0.1:{RC_PORT}"
RCLONE_CONF = os.environ.get("FILEHUB_RCLONE_CONF", "/tmp/rclone.conf")
STATE_DB = os.environ.get("FILEHUB_STATE", "/state/filehub.db")
TS_SOCKS = os.environ.get("FILEHUB_TS_SOCKS", "")  # host:port of the Tailscale sidecar's SOCKS5 proxy
TRASH = ".trash"
TRASH_DAYS = 30
TRASH_BATCH = re.compile(r"^([0-9]{8}-[0-9]{6})-[0-9a-f]{6}\Z")
JOB_SLOTS = 2
UPLOAD_IDLE = 60  # seconds without a byte before an upload is given up
SSH_KEY = os.environ.get("FILEHUB_SSH_KEY", "/secret/ssh/id_ed25519")
KNOWN_HOSTS = os.environ.get("FILEHUB_KNOWN_HOSTS", "/secret/ssh/known_hosts")
CHUNK = 256 * 1024

# Credential and secret stores, matched case-insensitively on any path component (directories) or on
# the file name (files), anywhere below a storage root.
BLOCKED_DIRS = {".ssh", ".gnupg", ".aws", ".kube", ".docker", ".password-store", "keychains", ".azure", ".gcloud",
                ".config/gh", ".config/gcloud", ".codex", ".vault", "credentials", ".terraform.d", ".tailscale",
                ".config/rclone", ".config/sops", ".local/share/keyrings", ".mozilla", "firefox/profiles", ".pki", ".git", ".claude",
                # Agent and tool config dirs that hold tokens and secret stores (QA 2026-11-07 found
                # .orca/orcad-secret-store-*.json, .config/orca/agent-hooks/endpoint.env, .hermes/…/.envrc).
                ".orca", ".config/orca", ".hermes", ".config/hermes", ".config/claude", ".config/codex", ".gemini",
                # where agent-skills' install.py moves replaced skill folders, state and all (browser logins:
                # Fable 2026-12-11); a skill folder there would show it
                ".agent-skills-archive",
                ".config/op", ".op", ".cloudflared", ".wrangler", ".oci", ".minikube", ".talos", ".config/bitwarden cli",
                "bitwarden", ".bitwarden", "keyrings", ".secrets", "secrets", ".config/1password", ".1password",
                ".config/doctl", ".config/hub", ".config/netlify", ".config/vercel", ".netlify", ".vercel",
                # their Windows and macOS homes, Copilot's token, Playwright's saved logins (code-review 2026-12-10)
                "roaming/rclone", "roaming/github cli", "application support/doctl", "application support/rclone",
                ".config/github-copilot", "github-copilot", ".auth",
                # shell sessions and history databases, Syncthing's keys (code-review 2026-12-10)
                ".zsh_sessions", ".bash_sessions", ".local/share/atuin", "application support/syncthing", ".config/syncthing",
                ".local/state/syncthing", "local/syncthing",
                # Windows credential stores, matched by their last two components so a legacy junction
                # ("Application Data", "Local Settings") cannot reach them under another name; the
                # junctions themselves are refused too.
                "microsoft/credentials", "microsoft/protect", "microsoft/vault", "microsoft/crypto",
                "application data", "local settings"}
# Cookie stores and exports: Chrome/Electron "Cookies" and "Extension Cookies" (+ -journal), Firefox
# cookies.sqlite (+ -wal, -shm), Safari *.binarycookies, and cookies.txt-style exports from yt-dlp and browser
# add-ons ("cookie-jar.txt", "www.youtube.com_cookies (1).txt", "youtube cookies.txt", "cookies.work.txt",
# "x.cookies.json", "cookies.txt.bak"). A recipe called "christmas-cookies.txt" is hidden too: the
# over-blocking side (code-review 2026-12-09), and so are "mycookies.txt", "fortunecookies.txt" and a folder
# "cookies.old/". No ".+": in rclone it would cross "/" (Fable). No repeated group whose body can also take
# its separator: Python's re backtracked exponentially on "Cookie_a_…_a.mp4"; what is left is quadratic at
# worst, and blocked() hides components longer than any disk allows.
# Copies keep a store's name with a tail, and every exact name below takes it (code-review and Fable
# 2026-12-09): "Cookies (1)", "Cookies 2", "Cookies copy", "Login Data - Copy", "cookies.txt.1", "auth.json.bak",
# "x.pem.bak", ".zsh_history.bak", "cookies.txt~". PRE_TAIL is the same marks before an extension, where Finder
# and Explorer put them, on every exact name that has one ("auth copy.json", "cookies 2.sqlite", "k3s - Copy.yaml",
# "wg0 copy.conf": code-review 2026-12-10). [0-9], not \d: RE2's \d is ASCII, Python's any digit ("Cookies (١)").
# Up to three marks ("Cookies - Copy - Copy", "auth.json.bak.1", "auth.json.2026-12-10"), GNOME's "(copy)" and
# "(another copy)", a bare number ("Cookies2"), compressed copies (".gz"), and "Copy of " in front (Fable
# 2026-12-10). Bounded, and every repeated mark starts with a separator: no exponential backtracking.
MARK = (r" copy( [0-9]+| \([0-9]+\))?| - copy( \([0-9]+\))?| ?\(((another|[0-9]+(st|nd|rd|th)) )?copy( [0-9]+)?\)| ?\([0-9]+\)|"
        r" [0-9]+|[._-](backup|bak[0-9]*|old|orig|save|tmp|new|copy|rej|dist|enc|b64|txt|[0-9]+)|"
        # Chinese Finder and Explorer ("auth 副本.json", "auth - 副本 (2).json", "auth 拷贝 2.json", "auth的副本"),
        # Syncthing's and Dropbox's conflict copies (Fable 2026-12-10)
        r"( - | ?)(副本|拷贝)( [0-9]+| \([0-9]+\))?|的副本|\.sync-conflict-[0-9]{8}-[0-9]{6}-[0-9a-z]{7}|\.~[0-9]+~|#|"
        r" ?\([^()/]*conflicted copy[^()/]*\)")
# ... and archives of a store: "auth.json.tar.gz", "Cookies.7z" (Fable 2026-12-10)
COPY_TAIL = r"[0-9]*(" + MARK + r"|\.(gz|xz|bz2|zst|zip|tar|tgz|7z|rar|lz4|lzma|br|z|part|partial|crdownload)|~){0,4}"
PRE_TAIL = r"[0-9]*(" + MARK + r"){0,4}"
COOKIE_FILES = (r"((extension )?cookies|cookies" + PRE_TAIL + r"\.sqlite3?)(-wal|-shm|-journal)?|.*\.binarycookies|"
                r".*cookies?([^a-z/][^/]*)?\.(txt|json|db|pkl|jar|zip)")
BLOCKED_FILES = re.compile(
    r"^(copy of |#)?(\.homelab.*|\.env(\..*)?|\.credentials\.json|\.claude\.json|\.netrc|\.git-credentials|\.npmrc|\.pypirc|"
    r"\.vault-token|\.pgpass|\.my" + PRE_TAIL + r"\.cnf|id_(rsa|dsa|ecdsa|ed25519)(_sk)?(-cert)?(\.pub)?|.*\.(pem|key|p12|pfx|kdbx|keychain-db)|"
    r"auth" + PRE_TAIL + r"\.json|credentials(" + PRE_TAIL + r"\.json)?|secrets?" + PRE_TAIL + r"\.(json|ya?ml|toml)|kubeconfig|"
    r"(k3s|rke2)" + PRE_TAIL + r"\.yaml|talosconfig|.*\.tfstate(\.[0-9]+)?(\.backup)?|"
    r"(terraform|.*\.auto)" + PRE_TAIL + r"\.tfvars(\.json)?|\..*\.sw[a-p]|.*\.ovpn|wg[0-9]*" + PRE_TAIL + r"\.conf|.*_history|\.(bash|zsh)rc|\.profile|\.zshenv|\.zprofile|\.bash_profile|\.bash_login|(login data( for account)?|(account )?web data)(-journal)?|" + COOKIE_FILES + r"|key[34]" + PRE_TAIL + r"\.db|logins" + PRE_TAIL + r"\.json|"
    # Exact file names and kinds (ignoring case): env files with any suffix (.env*, .envrc*, *.env, *.env.*),
    # key and key-store files, .terraformrc, .claude.json* and .credentials.json* (backups too), wallets.
    r"\.env.*|.*\.env|.*\.env[._-].*|.*\.(keyring|jks|keystore|gpg|age|asc|kdb|1pux|ppk|wallet)|\.s3cfg|\.boto|\.dockercfg|\.htpasswd|"
    r"\.git-credentials.*|\.terraformrc|terraform" + PRE_TAIL + r"\.rc|\.claude" + PRE_TAIL + r"\.json.*|\.credentials" + PRE_TAIL + r"\.json.*|"
    r"wallet" + PRE_TAIL + r"\.dat|rclone" + PRE_TAIL + r"\.conf|\.yarnrc(\.yml)?|_netrc|\.authinfo(\.gpg)?|\.mylogin\.cnf|kaggle\.json|\.viminfo|\.lesshst|"
    r"history\.sqlite|local-edits-[^/]*\.patch|"  # install.py --pull: a node's local edits to agent-skills (code-review)
    r"(.*[._ -])?creds?" + PRE_TAIL + r"\.(json|ya?ml|toml|txt|env|ini))" +
    COPY_TAIL + "$", re.I)
# Folders named for the credential files they hold (cookiecutter's ".envs/.production/.postgres", an
# "env.d", a "kubeconfig/" folder): hidden with all they hold.
# Folders named like a credential file (".env.production/", ".environments/", "id_rsa/", "office.ovpn/", a
# ".env/" holding env files): hidden with all they hold ("cookies.db/", "x.binarycookies/" too: Fable 2026-12-09).
# A virtualenv called ".env" is hidden too (it does not move to another machine anyway; a copy says what it left
# out). Every "*_history" name is hidden, file or folder, as on main: a list of tools' names missed
# cqlsh, lftp, rlwrap and PowerShell histories, and a file rule wider than the folder rule let a copy of a
# visible "price_history/" say whether a hidden file of that name was at the target (code-review and Fable
# 2026-12-10). Accepted: data folders such as "price_history/" stay hidden, as they were on main.
BLOCKED_FILE_FOLDERS = BLOCKED_FILES
# ... and "cookies/" (a yt-dlp or Playwright cookie jar: cookies/<site>.json), everywhere. Accepted false
# positives: a notes folder "Recipes/Cookies" and the "cookies" npm package in node_modules (an exception
# for node_modules let a rename into one show the jar; code-review and Fable 2026-12-09).
BLOCKED_FOLDER_NAMES = re.compile(r"^(\.envs|\.?env\.d|[^/]+\.env\.d|kubeconfigs?|cookies|local storage|session storage|indexeddb)$", re.I)
# Kubeconfigs and SSH keys saved under another name ("homelab-kubeconfig.yaml", "kube_config_cluster.yml",
# "kubeconfig~", "id_rsa.bak", "id_rsa2", "id_ed25519_github", "id_rsa (1)", "k3s.yaml.bak", "talosconfig.yaml"): files only, after the code/media exception, so "kubeconfig.go" or "kubeconfig_test.py" in a
# source tree stay (code-review 2026-12-09).
KEY_FILES = re.compile(r"^((.*[._ -])?kube[_-]?configs?([0-9._ (~-].*)?|(.*[._ -])?id_(rsa|dsa|ecdsa|ed25519)([0-9._ (~-].*)?|"
                       r"(.*[._ -])?(k3s|rke2)([._ -][^/]*)?\.ya?ml([._ (~-].*)?|talosconfig([0-9._ (~-].*)?)$", re.I)
# Credential words, in any path component (folders too), after QA rounds 2 and 3 (2026-11-07). Names are
# matched whole and ignoring case, and "." "-" "_" and space all separate words, so dotted macOS bundle
# names count: com.apple.Passwords, com.apple.PlatformSSOToken, com.apple.CryptoTokenKit.
#  - contained anywhere: token, secret, credential, password, passphrase, mnemonic, api key, service-account,
#    private-key, recovery/backup codes, seed phrase. "tokeniz…" and "secretar…" are not words of this kind.
#  - key(s), seed(s), wallet(s) after a separator, anywhere ("aws.keydata", "x-keyfileStore"); at the start
#    of a name only as their own word or with a key-type suffix (keyfile, keypair, keyring, keyset, keystore,
#    keychain) and then a separator, digit, copy mark or the end (so not keyboard, monkey, seedling).
#    Over-blocking on purpose: folders such as "Secret Garden" or "Key West" are hidden too.
# A file whose extension is code or media (SAFE_EXT: .md, .py, .png, …) stays readable whatever its name;
# documents (.txt, .pdf, .docx, .xlsx, .csv) and config files do not.
CRED_WORDS = re.compile(
    # (no inner "^" or "$": rclone_filter reuses these inside folder rules, where a "$" could never match)
    r"^(.*(token|secret)|.*(token([^i]|i[^z])|secret([^a]|a[^r])|credential|password|passphrase|mnemonic|api[-_ .]?keys?|service[-_ .]?accounts?|"
    r"private[-_ .]?keys?|(recovery|backup)[-_ .]?codes?|seed[-_ .]?phrases?).*|"
    r".*[._ -](keys?|seeds?|wallets?).*|(keys?(file|pair|ring|set|store|chain)?s?|seeds?|wallets?)([._ ~(+,0-9-].*)?)$", re.I)
# camelCase key/seed/wallet words (case-sensitive): apiKey, PrivateKey.json, sshKeys; not MacKeyboard.
CAMEL_WORDS = re.compile(r"^.*[A-Za-z0-9](Key(file|pair|ring|set|store|chain|File|Pair|Ring|Set|Store|Chain)?s?|Seeds?|Wallets?)([^a-z].*)?$")
CAMEL_HINT = re.compile(r"key|seed|wallet")  # words CAMEL_WORDS can match, on fold()ed names


# Components of BLOCKED_DIRS with a copy or archive tail, on fold()ed names: the base it is a copy of (Fable
# 2026-12-10), on every component of an entry (".config.bak/gh": code-review 2026-12-10). None of these names
# ends in something a tail could take for its own.
DIR_PARTS = sorted({c for d in BLOCKED_DIRS for c in d.split("/")})
DIR_TAILS = re.compile(r"^(?:copy of )?(" + "|".join(re.escape(d) for d in DIR_PARTS) + ")" + COPY_TAIL + "$")


@functools.lru_cache(maxsize=1 << 16)
def dir_bases(name):
    """The BLOCKED_DIRS components a (fold()ed or lower()ed) name stands for: itself, and what it is a copy of."""
    m = DIR_TAILS.match(name)
    return frozenset((name, m.group(1))) if m else frozenset((name,))


def starts_entry(parts, pat):
    """Do these (folded) components stand for pat, component by component, copies included?"""
    return len(parts) == len(pat) and all(c in dir_bases(x) for x, c in zip(parts, pat))


@functools.lru_cache(maxsize=1 << 16)  # pure; blocked() asks for every component of every name (code-review)
def disk_key(name):
    """The name as a case-insensitive disk (APFS, NTFS) and clash() compare it: NFKC and casefold, no upper()
    (dotless "ı" and "i" are different letters there: code-review 2026-12-09). On ZFS and ext4 two such names
    are two entries: same-name checks there use same_name_key()."""
    return unicodedata.normalize("NFKC", name).casefold()


INVISIBLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0\u180b-\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
TRAILING = re.compile(r"[\s.]+$")  # "auth.json.", "server.pem ", "auth.json\u00a0" (NFKC: a space): Windows drops them


@functools.lru_cache(maxsize=1 << 16)
def fold(name):
    """For the credential rules: every name some disk or tool may treat as this one (NFKC, case). upper()
    first, so "ı" counts as "i" too: wider than any one disk (NTFS keeps "ı" apart, code-review 2026-12-09),
    which is the safe side for hiding. Same-name checks on a disk use disk_key()."""
    # Format characters and the other invisible ones that keep a name's look: "auth.json\u200b", "cr\u00adedentials",
    # variation selectors ("auth.json\ufe0f"), Hangul fillers, CGJ (Fable 2026-12-10)
    name = "".join(c for c in name if unicodedata.category(c) != "Cf" and not INVISIBLE.match(c))
    return unicodedata.normalize("NFKC", name).upper().casefold()


@functools.lru_cache(maxsize=1 << 16)
def hide_fold(name):
    """fold() for hiding (blocked()): also without trailing dots and blanks ("auth.json.", "server.pem ",
    "auth.json\u00a0"), which Windows drops and a reader overlooks (Fable 2026-12-10). Not for the write rules:
    on ext4 "WindowsPowerShell." is another folder, and a copy there carries it."""
    f = fold(name)
    return TRAILING.sub("", f) or f
SAFE_EXT = re.compile(
    r"^.*\.(md|markdown|rst|py|ipynb|js|mjs|cjs|ts|tsx|jsx|go|rs|java|kt|c|h|cc|cpp|hpp|rb|php|swift|lua|r|html?|css|scss|"
    r"svg|png|jpe?g|gif|webp|heic|bmp|tiff?|mp4|mkv|mov|webm|avi|m4v|mp3|m4a|flac|wav|ogg|aac|srt|vtt|ass|tex|bib|epub)$", re.I)
BLOCKED_ALLOW = re.compile(r"^(tokeniz(e|ed|er|ers|ation|ing)|secretar(y|ies)|tokenizer(_config)?\.json|special_tokens_map\.json|added_tokens\.json|tokenizer\.model|"
                           r"vocab\.json|merges\.txt)$", re.I)
# ... of which a skill folder hides all but merges.txt (a plain .txt doc there: SKILL_DOC). code-review 2026-12-10.
SKILL_HIDDEN_ALLOW = re.compile(BLOCKED_ALLOW.pattern.replace("|merges\\.txt", ""), re.I)
assert SKILL_HIDDEN_ALLOW.pattern != BLOCKED_ALLOW.pattern
# Any path component (folder or file) naming a password manager or key store, wherever it sits: macOS keeps
# 1Password in "Library/Group Containers/<team>.com.1password" and "Library/Application Support/1Password".
BLOCKED_COMPONENT = re.compile(r"^(.*(1password|bitwarden|keepass(xc)?|lastpass|dashlane|keychains?|password[-_ ]?store).*|"
                               r"(.*[^a-z0-9])?enpass.*)$", re.I)


BLOCKED_MSG = "不存在或受保护（凭据文件）"  # the same answer whether a protected path exists or not


class Blocked(PermissionError):
    """A credential path (BLOCKED_DIRS / BLOCKED_FILES)."""


class Hidden(Blocked):
    """A path that does not exist and whose name is protected either way: answered and audited exactly like
    Blocked, so neither the reply nor 操作日志 says which protected names exist (code-review 2026-12-09). The
    class only marks the case for callers that must tell (resolve_write: a write is a block either way)."""


# Agent skills (homelab develop.md 30), anchored at the storage root. "*" is one folder name of any
# spelling, still judged by every other rule.
#  - .claude and .codex stay blocked (login tokens, session logs, prompt history), but their skill folders
#    may be read on the hosts' home storages ("home": true), so the AI page's 上下文 list can open a skill
#    there. Only when spelled exactly (a case or Unicode variant stays blocked), only the first component
#    (".claude" / ".codex") is exempt, and only where the caller says the storage is a home (blocked()'s
#    home=): a vault's .claude/skills on the NAS, or app.py's own checks, stay blocked.
#  - .agents/skills and claude-config/skills are where most of the skills linked from ~/.claude/skills
#    really live (npx skills; claude-config/install.sh); since 2026-12-10 ~/agent-skills/skills (the
#    Forgejo agent-skills repo every node pulls) and ~/.cache/agent-skills/vendor (third-party skills it pins).
# In all of them, matched ignoring case: files are shown only if they are docs, code or media (skill_ext_ok:
# SAFE_EXT plus the SKILL_SH scripts),
# so the state a skill keeps beside SKILL.md (browser state, cookies, session logs, .mcp.json) stays hidden;
# directory copies out of them do the same (rclone_filter). None is writable (write_blocked): nothing can be
# put there for an agent to run.
SKILL_DIRS = [tuple(p.split("/")) for p in (".claude/skills", ".codex/skills", ".claude/plugins/cache/*/*/*/skills",
                                             ".claude/plugins/synced/*/*/skills", ".agents/skills", "claude-config/skills",
                                             "agent-skills/skills", "agent-skills/vendor",
                                             # where skills (and agents) were archived by hand on the MacBook: all of
                                             # claude-config/archive (README, agents/*.md, skills/), so that no folder
                                             # between the agent folder and a skill can leave the pattern (code-review
                                             # 2026-12-11: "archive" moved out of the trash)
                                             ".agents/skills-archive", "claude-config/archive")]
SKILL_EXEMPT = (".claude", ".codex")
SKILL_SH = ("sh", "bash", "zsh")  # scripts, beside SAFE_EXT; their names still get the credential-word rules
# ... and plain docs skills ship beside SKILL.md (requirements.txt, LICENSE, Makefile): in .agents/skills and
# claude-config/skills main showed these (code-review 2026-12-09). Not .json, .yaml or .toml: "oauth.yaml",
# ".mcp.json" and state files are config a skill keeps (agents/openai.yaml stays hidden with them).
SKILL_DOC = ("txt",)
SKILL_NAMES = re.compile(r"(license|licence|readme|notice|changelog|makefile|dockerfile)", re.I)
SKILL_WRITE_MSG = "skill 和 Claude 配置在文件页只读：请到 AI 页的上下文分区，或在主机上修改"
# agent-skills: an edit there is reset by the next pull on the nodes (install.py --pull), so not "上下文"
AGENT_SKILLS_MSG = "agent-skills 由仓库管理，在文件页只读：在笔记本的 ~/agent-skills 里修改，commit 并 push（各节点 15 分钟内拉取）"
# Copies of the agent folders and the skill folders in them ("agent-skills.bak", ".agents (1)", "claude-config.old",
# "Copy of skills", "vendor 2"; code-review 2026-12-11) hold the same state files: they get the same rules,
# as copies of BLOCKED_DIRS do (dir_bases). Not the .claude / .codex ones: those are BLOCKED_DIRS (hidden whole,
# copies too) outside a home's own skill folders, and there only their exact spelling is readable.
SKILL_COPY_DIRS = [p for p in SKILL_DIRS if p[0] not in SKILL_EXEMPT]
# Below the agent folder: "skills", "vendor", "archive", "skills-archive" (none ends in what a tail could take;
# every pattern has two parts, so a skill folder's parent is always the agent folder or its copy).
# The agent folder itself reads with AGENT_TAIL, as write_blocked() does: hidden as a copy only when it cannot be
# renamed out of the pattern either ("agent-skills.zip/" is an ordinary folder on both sides; Fable 2026-12-11).
SKILL_PARTS = sorted({c for p in SKILL_COPY_DIRS for c in p[1:] if c != "*"})
SKILL_TAILS = re.compile(r"^(?:copy of )?(" + "|".join(re.escape(d) for d in SKILL_PARTS) + ")" + COPY_TAIL + "$")
AGENT_NAMES = frozenset((".agents", "claude-config", "agent-skills"))  # AGENT_DIRS, one component each
assert all(p[0] in AGENT_NAMES and len(p) == 2 for p in SKILL_COPY_DIRS)
SKILL_FIRSTS = frozenset(p[0] for p in SKILL_DIRS)
# A copy of an agent folder is write-blocked (renamed, its skills would show their state), so here only the marks a
# folder copy gets: not the archive and download tails, nor ".txt", ".enc", ".b64", ".rej", ".dist" (files named
# "claude-config.zip" or "agent-skills.txt" are ordinary files: code-review and Fable 2026-12-11)
assert MARK.count("|rej|dist|enc|b64|txt|") == 1
AGENT_MARK = MARK.replace("|rej|dist|enc|b64|txt|", "|")
AGENT_TAIL = r"[0-9]*(" + AGENT_MARK + r"|~){0,4}"  # "~": what `mv -b` leaves (code-review 2026-12-11)
AGENT_TAILS = re.compile(r"^(?:copy of )?(" + "|".join(re.escape(d) for d in sorted(AGENT_NAMES)) + ")" + AGENT_TAIL + "$")
COPY_WRITE_MSG = "agent 和 skill 文件夹的副本名（如 agent-skills.bak、.agents (1)）在文件页只读：改名或挪走会让里面 skill 的状态文件显示出来，请在主机上处理"


@functools.lru_cache(maxsize=1 << 16)
def skill_bases(name):
    """The SKILL_PARTS a (fold()ed or lower()ed) name stands for: itself, and what it is a copy of."""
    m = SKILL_TAILS.match(name)
    return frozenset((name, m.group(1))) if m else frozenset((name,))


@functools.lru_cache(maxsize=1 << 16)
def agent_bases(name):
    """The AGENT_NAMES a (fold()ed or lower()ed) name stands for: itself, and what it is a copy of (AGENT_TAIL)."""
    m = AGENT_TAILS.match(name)
    return frozenset((name, m.group(1))) if m else frozenset((name,))


@functools.lru_cache(maxsize=1 << 16)
def readings(name):
    """A name as the skill and agent-folder rules read it: fold() (the write rules), hide_fold() (blocked()),
    lower(), and as rclone's (?i) RE2 reads it: ſ as s, and without the trailing blanks its rules allow, but no
    NFKC (an "（" stays itself; code-review and Fable 2026-12-11)."""
    low = name.lower()
    return frozenset((fold(name), hide_fold(name), low, TRAILING.sub("", low.replace("\u017f", "s")) or low))


def agent_copy(name):
    """The name is an agent folder (AGENT_NAMES) or a copy of one, in any reading."""
    return any(agent_bases(r) & AGENT_NAMES for r in readings(name))


def copy_bases(k):
    """How component k of a SKILL_COPY_DIRS pattern reads a name: the agent folder with AGENT_TAIL, the rest COPY_TAIL."""
    return agent_bases if k == 0 else skill_bases


def in_skill_dir(parts, any_case=False, anywhere=False, copies=True):
    """True for a path (list of components) at or below a skill folder of SKILL_DIRS; any_case compares every
    reading of a component (readings(): what a disk, blocked() or rclone treats as the same folder). anywhere:
    also below the root (a project's own .agents/skills: the file-type and write rules; the .claude/.codex
    exemption is only ever at the root). copies: copies of SKILL_COPY_DIRS' components count too."""
    rs = [readings(p) if any_case else frozenset((p,)) for p in parts]
    # only from a component that can start a pattern (.claude, .codex, an agent folder or its copy), and only as far
    # as the pattern goes: a deep path costs linear time (code-review 2026-12-11: 30,000 parts took 47 s)
    starts = [i for i in (range(len(rs)) if anywhere else range(min(1, len(rs))))
              if rs[i] & SKILL_FIRSTS or (copies and any(agent_bases(x) & AGENT_NAMES for x in rs[i]))]
    return any(len(rs) - i >= len(pat) and all(q == "*" or q in r or (copies and pat[0] not in SKILL_EXEMPT
                                                                       and any(q in copy_bases(k)(x) for x in r))
                                               for k, (q, r) in enumerate(zip(pat, rs[i:i + len(pat)])))
               for i in starts for pat in SKILL_DIRS)


def case_insensitive(s):
    """True unless the storage's config says "case_sensitive": true (the Linux homes: ext4). A storage not known
    to tell "Report" from "report" is compared as APFS and NTFS do: a NAS dataset may be
    casesensitivity=insensitive, and twins there must stay one name (Fable 2026-12-10). Windows always."""
    return is_windows(s) or s.get("case_sensitive") is not True


def same_name_key(s):
    """How the storage itself tells two names apart: disk_key on case-insensitive disks, exactly elsewhere
    (ZFS, ext4: "Photos" and "photos" are two folders; code-review and Fable 2026-12-10)."""
    return disk_key if case_insensitive(s) else (lambda n: n)


def is_windows(s):
    """A Windows host's storage ("windows": true, or a drive-letter root such as "/C:/Users/…")."""
    return s.get("windows") is True or bool(re.match(r"/?[A-Za-z]:([/\\]|$)", s.get("root") or ""))


def is_pool(s):
    """A pool of copied skill folders ("skills": true: nas-skills, filled by homelab scripts/skills_pool.py)."""
    return s.get("skills") is True


def is_home(s):
    """A host's home folder ("home": true in storages.json; a host's other disks are "kind": "host" too):
    the only storages where the skill folders in .claude / .codex are readable."""
    return s.get("home") is True


def skill_ext_ok(name):
    return bool(SAFE_EXT.fullmatch(name) or re.fullmatch(r".*\.(" + "|".join(SKILL_SH + SKILL_DOC) + ")", name, re.I)
                or SKILL_NAMES.fullmatch(name))


def load_storages():
    with open(os.environ.get("FILEHUB_STORAGES", "/config/storages.json"), encoding="utf-8") as f:
        items = json.load(f)
    # The MacBook is reached through the Tailscale sidecar; without it, it is not offered at all.
    return {s["id"]: s for s in items if s.get("via") != "tailscale" or TS_SOCKS}


STORAGES = {}  # loaded in main(); tests set it directly


# Writable homes make every auto-start or auto-executed location a way to run code on that machine. These
# may be read (unless blocked above) but never written, created, renamed, moved, trashed or copied into, at
# any depth; directory copies exclude them too. Components, matched case-insensitively.
WRITE_BLOCKED_DIRS = [tuple(p.split("/")) for p in (
    # Shared agent skills (npx skills, Codex) and their lock file (.skill-lock.json says where `npx skills
    # update` installs from): an agent runs what is put there. The whole folder, so it cannot be renamed or
    # trashed with its skills either (Fable, 2026-12-09).
    ".agents",
    # Claude Code's own config, linked from ~/.claude (skills, agents, CLAUDE.md, settings.json whose hooks
    # run commands). Edited through the 上下文 list or on the host.
    "claude-config",
    # The agent-skills checkout and its vendor cache (~/.cache/agent-skills): every node pulls the repo and
    # runs its install.py and bin/; the skills there are linked from ~/.claude/skills. Changed in the repo.
    # As with claude-config, a folder of that name anywhere counts (a note folder "agent-skills" too).
    "agent-skills",
    # ... and the cache as a path, outside AGENT_DIRS: ~/.cache cannot be renamed or moved away with it (the
    # links would break; a move into the NAS would leave the skills' state behind), and NAS copies of a home
    # leave the cache out (code-review 2026-12-11)
    ".cache/agent-skills",
    "library/launchagents", "library/launchdaemons", "library/startupitems", "library/loginitems",
    ".config/systemd", ".config/autostart", ".config/environment.d", ".config/fish", ".config/git", ".config/nvim",
    ".config/upstart", ".local/bin", ".vim", ".oh-my-zsh", ".bashrc.d", ".profile.d", ".cargo", ".ipython",
    ".local/lib", "library/python",
    # the XDG and newer homes of the same, and tools that run their config (code-review 2026-12-10)
    ".local/share/systemd", ".config/tmux", ".local/share/nvim", ".config/vim", ".config/powershell",
    ".jupyter", ".ipython", ".config/ghostty", ".config/direnv", ".config/wezterm", ".hammerspoon",
    "library/application support/iterm2/scripts", "library/application support/com.mitchellh.ghostty",
    "appdata/roaming/microsoft/windows/start menu/programs/startup",
    "documents/windowspowershell", "documents/powershell")]
WRITE_BLOCKED_FILES = re.compile(
    r"^(\.bash_logout|\.zlogin|\.zlogout|\.xprofile|\.xinitrc|\.xsession(rc)?|\.pam_environment|\.gitconfig|"
    r"\.vimrc|\.gvimrc|\.exrc|\.tmux\.conf|\.inputrc|\.wgetrc|\.curlrc|\.zshenv|\.zlogin|\.mkshrc|\.kshrc|\.cshrc|\.tcshrc|"
    r"\.condarc|\.pythonrc(\.py)?|\.irbrc|\.?lesskey|\.mailcap|authorized_keys2?|environment|rc|crontab|"
    r"\.bash_aliases|\.bash_functions|\.aliases|\.zshrc\.local|\.zprofile\.local|usercustomize\.py|sitecustomize\.py|"
    r"\.wezterm\.lua|direnvrc)$", re.I)
# Not here: CLAUDE.md, AGENTS.md, .mcp.json. This list also leaves names out of every folder copy, and a project
# backup without its CLAUDE.md is worse than the risk (Fable 2026-12-10); writable on the file page as on main.
# Python runs *.pth files only from site-packages (any venv); elsewhere .pth is a PyTorch checkpoint.
PTH_DIRS = ("site-packages", "dist-packages")


# Copies into the NAS ("kind": "data") carry these two along (a projects backup keeps its claude-config repo
# and its .agents/: code-review 2026-12-09); the skill state inside them is still left out (rclone_filter's
# skill rules, tighten_filter). They stay write-blocked everywhere: renamed or moved out of the pattern on the
# NAS, a skill folder would show its hidden state files (Fable 2026-12-09).
AGENT_DIRS = {(".agents",), ("claude-config",), ("agent-skills",)}


def runs_agents(s):
    """Storages where a skill or agent config put there could be run: every kind but the NAS's "data"."""
    return s.get("kind") != "data"


def skill_write(rel):
    """write_blocked because of a skill folder or agent/Claude config (for the message)."""
    parts = [p for p in rel.split("/") if p]
    return in_skill_dir(parts, any_case=True, anywhere=True) or any(agent_copy(p) for p in parts)


def write_msg(rel):
    """Why a write_blocked path is refused, for the user."""
    parts = [fold(p) for p in rel.split("/") if p]
    if "agent-skills" in parts:
        return AGENT_SKILLS_MSG
    if AGENT_NAMES & set(parts) or in_skill_dir(parts, anywhere=True, copies=False):
        return SKILL_WRITE_MSG
    if plain_write_blocked(parts):  # an autostart location holding a copy-named entry (code-review 2026-12-11)
        return WRITE_BLOCKED_MSG
    return COPY_WRITE_MSG if skill_write(rel) else WRITE_BLOCKED_MSG  # a copy: neither the repo nor 上下文 changes it


def write_blocked(rel):
    """True when writing at rel would touch an auto-start / auto-executed location (WRITE_BLOCKED_*), or a
    skill folder (SKILL_DIRS: readable, never writable). Components are fold()ed: on APFS "ſkills" is the
    same folder as "skills" (QA 2026-12-09)."""
    parts = [fold(p) for p in rel.split("/") if p]
    raw = [p for p in rel.split("/") if p]
    # in every reading blocked() hides in: renamed out of the pattern, a skill folder would show its state
    if in_skill_dir(raw, any_case=True, anywhere=True):
        return True
    if any(agent_copy(p) for p in raw):  # copies of the agent folders too (code-review 2026-12-11)
        return True
    return plain_write_blocked(parts)


def put_back_blocked(target):
    """write_blocked() for a put-back from the trash to where the item was, under the same name: nothing leaves a
    pattern, so the copy rules do not apply (agent copies trashed before they became write-blocked come back,
    code-review 2026-12-11); the auto-start rules and the agent and skill folders by their own names do."""
    parts = [fold(p) for p in target.split("/") if p]
    return plain_write_blocked(parts) or in_skill_dir(parts, anywhere=True, copies=False)


def plain_write_blocked(parts):
    """write_blocked() by the auto-start rules (WRITE_BLOCKED_*, .pth), on fold()ed components."""
    for pat in WRITE_BLOCKED_DIRS:
        n = len(pat)
        if any(tuple(parts[i:i + n]) == pat for i in range(len(parts) - n + 1)):
            return True
    if len(parts) > 1 and parts[-2] in PTH_DIRS and parts[-1].endswith(".pth"):
        return True
    return bool(parts) and bool(WRITE_BLOCKED_FILES.match(parts[-1]))


# Control characters, and the Unicode control pictures rclone shows them as (U+2400-241F, U+2421: its
# default encoding, in SFTP listings and before filtering). Fable, 2026-12-09.
CONTROL = re.compile("[\x00-\x1f\x7f\u2400-\u241f\u2421\ufffd\\udc80-\\udcff]")  # and names that are not UTF-8 (a GBK zip on a
# NAS: os.scandir gives surrogate escapes, rclone gives U+FFFD), hidden on both sides


def blocked(rel, is_dir=False, home=False, pool=False):
    """True when a storage-relative path is, or lies inside, a credential path. With is_dir the last
    component is a folder and gets the folder rules (no code/media exception), like rclone's. is_dir=None:
    not known (resolve()); file rules, except that a skill folder's file-type rule waits for the real read.
    home: the storage is a host's home (is_home), where .claude / .codex skill folders are readable; the
    default keeps them blocked. pool: a skills pool (is_pool), where every file two folders down is a
    skill's (nas-skills: <source>/<skill>/…). A folder's own name gets the folder rules only (rclone's file
    rules do not match folders), BLOCKED_FILE_FOLDERS among them: "price_history/" shows, ".env/" does not. Components are fold()ed: on APFS ".ſſh" is ".ssh" (QA 2026-12-09)."""
    orig = [p for p in rel.split("/") if p]
    if CONTROL.search(rel):  # names with control characters: Python's "$" and RE2 (rclone) disagree on them
        return True
    # Longer than any disk allows (255 characters at most): the name rules are quadratic at worst, so a
    # request cannot make one call take seconds (Fable 2026-12-09); NFKC can expand a name up to 18 times.
    if any(len(p) > 255 for p in orig):
        return True
    parts = [hide_fold(p) for p in orig]
    if any(len(p) > 1024 for p in parts):
        return True
    # exact spelling only; a file is judged by the folders above it, as the skill rule below (a file ".claude/skills"
    # is in .claude, not in a skill folder: code-review 2026-12-11)
    exempt = home and in_skill_dir(orig[:-1] if is_dir is False else orig) and orig[0] in SKILL_EXEMPT
    for i in range(len(parts)):  # every 1- to 4-component window ending at i, at any depth
        if i == 0 and exempt:  # the ".claude" / ".codex" of a skill folder (SKILL_DIRS)
            continue
        if any("/".join(c) in BLOCKED_DIRS for j in range(max(0, i - 3), i + 1)
               # both readings: hide_fold (NFKC) and lower() (rclone's (?i)); a mark's wildcard can take a character
               # NFKC turns into "(" or "/" (".config (（conflicted copy)": Fable 2026-12-10)
               for c in itertools.product(*(dir_bases(x) | dir_bases(o.lower()) for x, o in zip(parts[j:i + 1], orig[j:i + 1])))):
            return True
    if any(BLOCKED_COMPONENT.match(p) or BLOCKED_COMPONENT.match(o.lower()) for p, o in zip(parts, orig)):  # password managers, key stores
        return True
    for p in (orig if is_dir else orig[:-1]):  # folders: a credential word hides everything below them,
        # and so does a folder named for credentials kept as files (BLOCKED_FOLDER_NAMES; Fable 2026-12-09)
        if CRED_WORDS.match(p) or CRED_WORDS.match(hide_fold(p)) or CAMEL_WORDS.match(p) \
                or BLOCKED_FOLDER_NAMES.match(p) or BLOCKED_FOLDER_NAMES.match(hide_fold(p)) \
                or BLOCKED_FILE_FOLDERS.match(p) or BLOCKED_FILE_FOLDERS.match(hide_fold(p)):
            return True
    # skill folders: docs, code, media. The folder is above the file (rclone's sk rule needs a "/" after it: a
    # file "skills.zip" in .agents is not a skill folder), in every reading (readings(): code-review 2026-12-11)
    if is_dir is False and (in_skill_dir(orig[:-1], any_case=True, anywhere=True) or (pool and len(parts) > 2)) \
            and not skill_ext_ok(orig[-1]):
        return True
    return bool(orig) and is_dir is not True and (name_blocked(orig[-1]) or name_blocked(hide_fold(orig[-1])))


def name_blocked(name):
    """The last component: exact allowed names, then exact blocked names, then code/media files are fine,
    then credential words (the same order as rclone_filter's rules)."""
    if BLOCKED_ALLOW.match(name):
        return False
    if BLOCKED_FILES.match(name):
        return True
    if SAFE_EXT.match(name):
        return False
    return bool(CRED_WORDS.match(name) or CAMEL_WORDS.match(name) or KEY_FILES.match(name))


def resolve(sid, path, is_dir=None):
    """(storage, normalised path relative to its root) or raises ValueError. is_dir: the kind the caller
    means (a folder to create, a folder job's source); None: not known, the path's real kind decides."""
    s = STORAGES.get(sid)
    if not s:
        raise ValueError("unknown storage")
    rel = posixpath.normpath("/" + (path or "").replace("\\", "/")).lstrip("/")
    if rel in (".", ""):
        rel = ""
    if rel == ".." or rel.startswith("../") or "\x00" in rel:
        raise ValueError("bad path")
    # Windows (win-station) drops trailing dots and spaces and knows ADS (":") and 8.3 short names
    # ("KUBE~1"); any of these could dodge the blocklist, so they are refused outright.
    for part in rel.split("/") if rel else []:
        if ":" in part or re.search(r"~\d", part) or part != part.rstrip(". ") or not part.strip(". "):
            raise ValueError("bad path")
    if is_dir is not None:
        if blocked(rel, is_dir=is_dir, home=is_home(s), pool=is_pool(s)):
            raise Blocked("blocked path")
        return s, rel
    if blocked(rel, is_dir=None, home=is_home(s), pool=is_pool(s)):  # a folder or a file: the read checks again with the kind
        # A folder is judged by the folder rules, as listings and copies judge it ("price_history/"); a name
        # that is not there gets the same 403, audited as missing (code-review 2026-12-09).
        either = blocked(rel, is_dir=True, home=is_home(s), pool=is_pool(s))  # protected as a folder too
        try:
            try:  # not through a link partway along (os.lstat follows one): that would look outside the storage
                check_no_links(s, posixpath.dirname(rel), want_dir=True)
            except (FileNotFoundError, NotADirectoryError):
                k = None
            else:
                k = kind_or_none(s, rel)
        except Exception:  # noqa: BLE001 - the storage cannot tell now: protected either way is 403, else retry
            if either:
                raise Blocked("blocked path") from None
            raise
        if k is None:
            raise Hidden("blocked path")
        if k != "dir" or either:
            raise Blocked("blocked path")
    return s, rel


def kind_unlinked(s, rel):
    """kind_or_none() after the folders above rel are checked for links: a link, or a path through one, is
    missing, as listings show it, whatever is behind it (os.lstat and an SFTP listing follow a link in a parent;
    code-review 2026-12-10). Other errors (SFTP down) are raised."""
    try:
        check_no_links(s, posixpath.dirname(rel), want_dir=True)
    except FileNotFoundError:
        return None
    return kind_or_none(s, rel)


def kind_or_none(s, rel):
    """kind_of(), with None for a missing path or a link; other errors (SFTP down) are raised, so a passing
    failure is a 502 the page retries, not a 403."""
    try:
        return kind_of(s, rel)
    except (FileNotFoundError, NotADirectoryError, Refused):
        return None


LISTING = {}  # (storage, dir) -> (time, {name: is_dir}); real entries only (rclone skips symlinks)
LISTING_TTL = 20


def parse_time(t):
    """rclone ModTime (RFC 3339, up to nanoseconds, any offset) -> unix seconds."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)?$", t)
    if not m:
        return 0
    return int(datetime.datetime.fromisoformat(m.group(1) + (m.group(2) or "Z").replace("Z", "+00:00")).timestamp())


def real_entries(s, rel, fresh=False):
    key = (s["id"], rel)
    hit = LISTING.get(key)
    if hit and not fresh and time.time() - hit[0] < LISTING_TTL:
        return hit[1]
    if len(LISTING) > 2000:  # bounded: browsing adds one entry per directory
        LISTING.clear()
    fs, path = remote(s, rel)
    got = rc("operations/list", {"fs": fs, "remote": path, "opt": {"noMimeType": True, "noModTime": True}}, timeout=45)
    names = {e["Name"]: bool(e.get("IsDir")) for e in got.get("list") or []}
    LISTING[key] = (time.time(), names)
    return names


def check_no_links(s, rel, want_dir):
    """Refuse a path that passes through a symlink anywhere, not only at its end.

    Local (NFS): lstat every component. SFTP: every component must appear in its parent's listing,
    and rclone (skip_links) leaves symlinks out of listings, so a link never validates. Raises
    FileNotFoundError, which the caller reports as missing.

    Both match each component's exact spelling against the real directory entries, also on a
    case-insensitive disk (APFS, NTFS): blocked() has a case-sensitive rule (CAMEL_WORDS: "sshKeys"),
    so "x/sshkeys" must not reach a real "x/sshKeys".
    """
    parts = rel.split("/") if rel else []
    if not parts and not want_dir:  # the storage root is a directory: never served as a file (rclone lists it)
        raise FileNotFoundError
    if s["type"] == "local":
        cur = s["root"]
        real_parts = []
        for i, part in enumerate(parts):
            # A case- or normalisation-insensitive disk (APFS, NTFS) opens "sshKeys" for "sshkeys" or for a
            # Kelvin-sign "K": where a case-sensitive rule could apply (CAMEL_WORDS), find the entry's real
            # name and judge the real path. Only for such components, so big folders are not listed for
            # every request.
            if CAMEL_HINT.search(fold(part)):
                entries = os.listdir(cur)
                real = part if part in entries else next((n for n in entries if disk_key(n) == disk_key(part)), None)
                if real is None:
                    raise FileNotFoundError
                real_rel = "/".join(real_parts + [real])
                if real != part and blocked(real_rel, is_dir=(i < len(parts) - 1) or want_dir, home=is_home(s), pool=is_pool(s)):
                    raise FileNotFoundError  # reported as missing: the real name stays unsaid
                real_parts.append(real)
            else:
                real_parts.append(part)
            cur = os.path.join(cur, part)
            st = os.lstat(cur)
            if stat.S_ISLNK(st.st_mode):
                raise FileNotFoundError
            last = i == len(parts) - 1
            if not last and not stat.S_ISDIR(st.st_mode):
                raise FileNotFoundError
            if last and stat.S_ISDIR(st.st_mode) != want_dir:
                raise FileNotFoundError
        # The whole real path, every folder (and the end, for a folder) by the folder rules: also catches a
        # folder such as "secrets.md/" entered by its exact name. Reported as missing.
        if blocked("/".join(real_parts), is_dir=want_dir, home=is_home(s), pool=is_pool(s)):
            raise FileNotFoundError
        root = os.path.realpath(s["root"])
        if os.path.commonpath([root, os.path.realpath(cur)]) != root:
            raise FileNotFoundError
        return
    for i, part in enumerate(parts):
        parent = "/".join(parts[:i])
        # Reading a file re-checks without the cache, so a directory swapped for a link is caught.
        names = real_entries(s, parent, fresh=not want_dir)
        last = i == len(parts) - 1
        if part not in names or (not last and not names[part]) or (last and names[part] != want_dir):
            raise FileNotFoundError
    if blocked(rel, is_dir=want_dir, home=is_home(s), pool=is_pool(s)):  # names are exact here: a folder like "secrets.md/" by the folder rules
        raise FileNotFoundError


def remote(s, rel):
    """rclone fs string and remote path for a storage."""
    root = s["root"].rstrip("/")
    if s["type"] == "local":
        return root, rel
    return f'{s["id"]}:{root}', rel


# ---------------------------------------------------------------- rclone rcd

def write_rclone_conf(path):
    lines = []
    for s in STORAGES.values():
        if s["type"] != "sftp":
            continue
        lines += [f'[{s["id"]}]', "type = sftp", f'host = {s["host"]}', f'user = {s["user"]}', f"key_file = {SSH_KEY}",
                  f"known_hosts_file = {KNOWN_HOSTS}", "host_key_algorithms = ssh-ed25519",  # known_hosts pins ed25519 only
                  "shell_type = none", "disable_hashcheck = true",
                  "skip_links = true", "idle_timeout = 2m"]
        if s.get("via") == "tailscale":
            lines.append(f"socks_proxy = {TS_SOCKS}")
        lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def start_rclone():
    conf = RCLONE_CONF
    write_rclone_conf(conf)
    cmd = [RCLONE, "rcd", "--rc-addr", f"127.0.0.1:{RC_PORT}", "--rc-no-auth", "--rc-serve", "--config", conf, "--skip-links",
           "--contimeout", "8s", "--timeout", "60s", "--log-level", "NOTICE", "--cache-dir", "/tmp/rclone-cache"]
    proc = subprocess.Popen(cmd)
    for _ in range(50):
        try:
            urllib.request.urlopen(urllib.request.Request(RC + "/rc/noop", data=b"{}", headers={"Content-Type": "application/json"}), timeout=1)
            return proc
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("rclone rcd did not start")


def rc(method, args, timeout=30):
    req = urllib.request.Request(f"{RC}/{method}", data=json.dumps(args).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", "")
        except Exception:
            msg = str(e)
        words = re.sub(r'"(?:[^"\\]|\\.)*"', '""', msg)  # not the quoted path (a folder "permission denied")
        kind = RcNotFound if e.code == 404 else RcDenied if re.search(r"permission denied", words, re.I) else RcError
        raise kind(msg, e.code) from None
    except (http.client.HTTPException, ValueError) as e:  # cut short or not JSON: rclone restarting (code-review 2026-12-09)
        raise RcError(f"rclone: {e.__class__.__name__}", 502) from None


class RcError(IOError):
    """An rclone rc call that failed; status is its HTTP status (404: rclone found no such file or folder)."""

    def __init__(self, msg, status):
        super().__init__(msg)
        self.status = status


class RcNotFound(RcError, FileNotFoundError):
    """rclone found no such file or folder (404): missing, like a local FileNotFoundError."""


class RcDenied(RcError, PermissionError):
    """The host refused (no permission, e.g. a Mac's ~/Desktop without Full Disk Access): 403, not a 502 the
    page would retry as a restart (code-review 2026-12-09)."""


# ---------------------------------------------------------------- operations

def list_dir(s, rel, hidden):
    check_no_links(s, rel, want_dir=True)
    out = []
    if s["type"] == "local":
        base = os.path.join(s["root"], rel)
        with os.scandir(base) as it:
            for e in it:
                st = e.stat(follow_symlinks=False)
                if e.is_symlink():
                    continue
                out.append({"name": e.name, "dir": e.is_dir(follow_symlinks=False), "size": 0 if e.is_dir(follow_symlinks=False) else st.st_size,
                            "mtime": int(st.st_mtime)})
    else:
        fs, path = remote(s, rel)
        got = rc("operations/list", {"fs": fs, "remote": path, "opt": {"noMimeType": True}}, timeout=45)
        for e in got.get("list") or []:
            mt = parse_time(e.get("ModTime") or "")
            out.append({"name": e["Name"], "dir": bool(e.get("IsDir")), "size": max(0, e.get("Size") or 0), "mtime": mt})
    rows = []
    for e in out:
        child = (rel + "/" + e["name"]).lstrip("/")
        if blocked(child, e["dir"], home=is_home(s), pool=is_pool(s)) or (not hidden and e["name"].startswith(".")):
            continue
        rows.append(e)
    rows.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return rows


def storages_view():
    out = []
    for s in STORAGES.values():
        row = {k: s.get(k) for k in ("id", "label", "group", "type", "readonly", "kind")}
        row["readonly"] = not writable(s)
        if s["type"] == "local":
            # A hard NFS mount blocks while TrueNAS is down: never wait on it in the request.
            fut = POOL.submit(os.statvfs, s["root"])
            try:
                st = fut.result(timeout=2)
                row.update(online=True, total=st.f_blocks * st.f_frsize, free=st.f_bavail * st.f_frsize)
            except Exception:
                row.update(online=False)
        else:
            row["online"] = PROBE.get(s["id"])
        out.append(row)
    return out


PROBE = {}
POOL = concurrent.futures.ThreadPoolExecutor(max_workers=8)
RCLONE_PROC = None


def probe_loop():
    """SFTP hosts can be off (mbp, ubuntu-5090, win-station): check each one in the background."""
    while True:
        for s in [x for x in STORAGES.values() if x["type"] == "sftp"]:
            fs, path = remote(s, "")
            try:
                rc("operations/list", {"fs": fs, "remote": path, "opt": {"dirsOnly": True, "noModTime": True}}, timeout=12)
                PROBE[s["id"]] = True
            except Exception:
                PROBE[s["id"]] = False
        time.sleep(60)


# ---------------------------------------------------------------- writes: policy

def writable(s):
    return s.get("readonly") is False and s.get("kind") != "app"


def in_trash(rel, s=None):
    """At or below the trash: in any spelling where the disk folds case (APFS: ".Trash" is the same folder,
    code-review 2026-12-10); exactly on a case-sensitive storage, where ".Trash" is someone's own folder (Fable)."""
    first = rel.split("/")[0]
    return first == TRASH or ((s is None or case_insensitive(s)) and disk_key(first) == TRASH)


class Refused(Exception):
    """A write the policy does not allow; the message is shown to the user."""


class Conflict(Exception):
    def __init__(self, names):
        super().__init__("conflict")
        self.names = names


class Stale(Exception):
    """An upload's if_match precondition failed: the file is not at the version the writer read."""
    def __init__(self, current):
        super().__init__("stale")
        self.current = current  # the file's version now, None when it is gone


def check_name(name):
    """A new file or folder name (mkdir, rename, upload): one path component."""
    if not isinstance(name, str) or not name or len(name.encode()) > 255 or name in (".", "..") or "/" in name \
            or "\\" in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise Refused("名称不合法")
    return name


def resolve_write(sid, path, what="目标", allow_trash=False, is_dir=None):
    """resolve() plus: the storage takes writes, and the path is not in the trash (only move_to_trash writes
    there; moving something back out of it is allowed)."""
    try:
        s, rel = resolve(sid, path, is_dir)
    except Hidden:  # writing (or deleting) a protected name is a block whether it is there or not
        raise Blocked("blocked path") from None
    if not writable(s):
        raise Refused(f"{s.get('label') or sid} 是只读的")
    if in_trash(rel, s) and not (allow_trash and disk_key(rel) != TRASH):  # the trash itself never moves (Fable)
        raise Refused(f"{what}不能在回收站里")
    # Moving something back out of the trash: the target is checked. Not out of a skill folder kept in the
    # trash: moved elsewhere whole, its state files would show (code-review 2026-12-09).
    if write_blocked(rel) and not (allow_trash and in_trash(rel, s) and not in_skill_dir(rel.split("/"), any_case=True, anywhere=True)):
        raise WriteBlocked(write_msg(rel))
    return s, rel


def check_target(s, rel, is_dir):
    """A name typed for mkdir, rename or upload, after resolve_write() judged it as the kind written. A name
    blocked() hides as the other kind is refused too, so the answer does not depend on whether a hidden entry
    of that kind is there: a file "kubeconfigs" or "env.d" (folders hidden by BLOCKED_FOLDER_NAMES), a folder
    named by KEY_FILES ("kubeconfig-templates/", "github_id_rsa/": Fable 2026-12-10, in transfers as well). History
    names are hidden alike for both kinds (code-review 2026-12-10). Left (code-review and Fable 2026-12-09): a
    code or doc file whose name has a credential word ("token_utils.py") next to a hidden folder of that
    name, since refusing those would refuse ordinary uploads."""
    name = posixpath.basename(rel)
    if not name:
        return
    if is_dir:
        other = blocked(rel, is_dir=False, home=is_home(s), pool=is_pool(s))
    else:
        other = bool(BLOCKED_FOLDER_NAMES.match(name) or BLOCKED_FOLDER_NAMES.match(hide_fold(name)))
    if other:
        raise Blocked("blocked path")



WRITE_BLOCKED_MSG = "这个位置不能写入（开机自启动或会被自动执行的配置）"


class WriteBlocked(Refused):
    pass


SUBTREE_MAX = 200  # folder listings one subtree_has() may take (twins at every level multiply them)


def listing_or_none(s, rel, dirs_only):
    """The names in the folder rel (folders only with dirs_only), or None when it is missing or not a
    folder. Any other failure (a timeout, SFTP down) is raised: the checks that use this must not take an
    unreadable folder for an empty one (Fable, 2026-12-09)."""
    try:
        if s["type"] == "local":
            with os.scandir(os.path.join(s["root"], rel)) as it:
                return [e.name for e in it if not dirs_only or e.is_dir(follow_symlinks=False)]
        return [n for n, d in real_entries(s, rel, fresh=True).items() if not dirs_only or d]
    except (FileNotFoundError, NotADirectoryError):
        return None
    except IOError as e:
        if s["type"] != "local":
            if getattr(e, "status", None) == 404:
                return None
            # rclone quotes the path in its errors ("error listing \"Not Found/x\": connection lost"): judge only
            # its own words (code-review 2026-12-09)
            words = re.sub(r'"(?:[^"\\]|\\.)*"', '""', str(e))
            if re.search(r"not found|not a directory|is a file", words, re.I):
                return None
        raise


def subtree_has(s, base, rest, _left=None, hide=True):
    """True when base/rest[0]/rest[1]/… exists, each component matched as a case-insensitive disk would
    (fold()). Every such twin is followed, not only the first: a case-sensitive source can hold "WINDOWS"
    next to "Windows", and NTFS merges both into one folder (code-review 2026-12-09). At most SUBTREE_MAX
    listings, then Refused (so many twins are refused, not walked). hide: names as blocked() reads them (hide_fold,
    copies of an entry); without, as the write rules do (on ext4 "WindowsPowerShell." is another folder)."""
    if not rest:
        return True
    left = _left if _left is not None else [SUBTREE_MAX]
    left[0] -= 1
    if left[0] < 0:
        raise Refused("这个文件夹里大小写不同的同名文件夹太多，无法检查，已拒绝")
    comp, more = rest[0], rest[1:]
    names = listing_or_none(s, base, dirs_only=bool(more))
    # as blocked() reads names: hide_fold, and copies ("gh (1)", "rclone.bak") stand for the entry (code-review)
    return any(subtree_has(s, (base + "/" + n).lstrip("/"), more, left, hide) for n in names or []
               if ((comp in dir_bases(hide_fold(n)) or comp in dir_bases(n.lower())) if hide else fold(n) == comp))


EXPOSE_MSG = "这个文件夹里有受保护的凭据目录，不能改名，也不能以别的名字移动或复制"


def exposes_blocked(s_src, src, target):
    """Renaming (or moving/copying under another name) the folder at src would let a credential path
    inside it escape the read blocklist, which matches whole components: ".config" -> "cfg" turns
    ".config/gh" into "cfg/gh", "Microsoft" -> "m" turns "microsoft/protect" into "m/protect". True when
    src's last components start a multi-component BLOCKED_DIRS entry that continues inside src and the
    target does not keep those components."""
    sparts = [hide_fold(p) for p in src.split("/") if p]
    lsparts = [p.lower() for p in src.split("/") if p]  # ... and as rclone reads it (blocked() reads both: code-review)
    # The target keeps the components only if rclone's filter (Go (?i): no NFKC, no ı) still matches them,
    # so lower() here, not fold(): ".config" -> "．config" would otherwise pass and carry .config/gh on.
    tparts = [p.lower() for p in target.split("/") if p]
    hparts = [hide_fold(p) for p in target.split("/") if p]  # ... and blocked() too (Fable 2026-12-10)
    for entry in BLOCKED_DIRS:
        pat = tuple(entry.split("/"))
        for k in range(1, len(pat)):
            if (starts_entry(sparts[-k:], pat[:k]) or starts_entry(lsparts[-k:], pat[:k])) \
                    and not (starts_entry(tparts[-k:], pat[:k]) and starts_entry(hparts[-k:], pat[:k])) \
                    and subtree_has(s_src, src, pat[k:]):
                return True
    return False


def pth_inside(s, rel):
    """Any *.pth directly inside the folder rel (a listing failure is raised, not taken for "none")."""
    return any(n.lower().endswith(".pth") for n in listing_or_none(s, rel, dirs_only=False) or [])


def forms_write_blocked(s_src, src, target):
    """Putting the tree at src (on s_src) at target would create a write-blocked path: target itself is
    one, or target's last components start a pattern that continues inside src (renaming a folder that
    holds systemd/user to ".config", or one holding LaunchAgents to "Library")."""
    if write_blocked(target):
        return True
    tparts = [fold(p) for p in target.split("/") if p]
    if tparts and tparts[-1] in PTH_DIRS and pth_inside(s_src, src):  # a folder becoming (or merged into) site-packages
        return True
    for pat in WRITE_BLOCKED_DIRS:
        for k in range(len(pat) - 1):
            if len(tparts) > k and tuple(tparts[-(k + 1):]) == pat[:k + 1] and subtree_has(s_src, src, pat[k + 1:], hide=False):
                return True
    return False


def kind_of(s, rel):
    """'dir', 'file' or None (missing, or a symlink, which is never followed or replaced)."""
    if rel == "":
        return "dir"
    if s["type"] == "local":
        try:
            st = os.lstat(os.path.join(s["root"], rel))
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(st.st_mode):
            raise Refused("目标是符号链接")
        return "dir" if stat.S_ISDIR(st.st_mode) else "file"
    parent, name = posixpath.split(rel)
    got = real_entries(s, parent, fresh=True).get(name)
    return None if got is None else ("dir" if got else "file")


def clash(s, rel, allow=None):
    return clash_entry(s, rel, allow)[0]


def clash_entry(s, rel, allow=None):
    """(kind, actual name) of an existing entry, see clash(); (None, None) when there is none.

    The kind of an existing entry whose name equals rel's last component ignoring case, or None.
    Case-insensitive on purpose: on the Macs (APFS) and Windows (NTFS) "A.txt" would replace "a.txt", so
    any such twin counts as a conflict. `allow` is a name that may match (the source of a case-only rename)."""
    if rel == "":
        return "dir", ""
    parent, name = posixpath.split(rel)
    if s["type"] == "local":
        names = {}
        with os.scandir(os.path.join(s["root"], parent)) as it:
            for e in it:
                names[e.name] = e.is_dir(follow_symlinks=False) if not e.is_symlink() else None
    else:
        names = dict(real_entries(s, parent, fresh=True))
        for n in sftp_links(s, parent):  # rclone's listing leaves links out: put them back as links
            names.setdefault(n, None)
    same = same_name_key(s)
    for n, d in sorted(names.items(), key=lambda x: x[0] != name):  # the exact name first, then twins
        if same(n) == same(name) and n != allow:  # the same "same name" as the disk's (case, NFKC; exact on ext4: Fable)
            if d is None:
                raise Refused("目标是符号链接")
            if n != name and blocked((parent + "/" + n).lstrip("/"), is_dir=bool(d), home=is_home(s), pool=is_pool(s)):
                # A protected entry that differs only in case (sshKeys vs sshkeys on a case-insensitive
                # disk): never overwrite or trash it, and never say what it is called.
                raise Blocked("blocked path")
            return ("dir" if d else "file"), n
    return None, None


def sftp_links(s, parent):
    """Names in an SFTP directory that are symlinks: present when rclone follows links, absent when it
    skips them. A write must never land on one (it would follow the link on the host)."""
    root = s["root"].rstrip("/")
    linked = rc("operations/list", {"fs": f'{s["id"]},skip_links=false:{root}', "remote": parent,
                                    "opt": {"noMimeType": True, "noModTime": True}}, timeout=45)
    plain = real_entries(s, parent)
    return [e["Name"] for e in linked.get("list") or [] if e["Name"] not in plain]


def fs_of(s, rel):
    """rclone fs string for a directory (or file) inside a storage."""
    root = s["root"].rstrip("/")
    path = root + ("/" + rel if rel else "")
    return path if s["type"] == "local" else f'{s["id"]}:{path}'


def forget(sid):
    """Drop cached SFTP listings of a storage after a write."""
    for k in [k for k in list(LISTING) if k[0] == sid]:  # list(): other threads add and clear entries
        LISTING.pop(k, None)


def rclone_filter(skill=False, src="", windows=False, plain_levels=0, agents=True, land=""):
    """Exclude credential and auto-start paths at any depth from a directory copy/move/check, in the same
    order blocked() decides (skill: the source is in a skill folder, so only docs, code and media files, as
    blocked() shows there). src: the folder being copied, which is the root of rclone's relative paths.
    windows: the target is a Windows storage (is_windows), so names NTFS resolves to another one stay behind.
    plain_levels: with skill, files this many levels down from src are plain files (a skills pool's own
    folders above <source>/<skill>/). Every rule carries its own case flag (no global IgnoreCase: the camelCase rule
    must stay case-sensitive). Name rules are made path-segment-only: rclone anchors {{re}} as (^|/)re$.
    land: where the folder lands on the target (dst/name), for the write rules that start above it."""
    # trailing dots and blanks, as hide_fold() drops them (literal characters: RE2 and Python read them alike)
    trail = "[\\s.\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*"

    def rx(r, flags="(?i)", tail=True):
        body = r.pattern.removeprefix("^").removesuffix("$")
        body = body.replace(".*", "[^/]*")  # never across "/": nor may any negated class match it
        body = re.sub(r"\[\^([^\]]*)\]", lambda m: "[^" + m.group(1) + ("" if "/" in m.group(1) else "/") + "]", body)
        return "{{" + flags + "(?:" + body + ")" + (trail if tail else "") + "}}"

    def esc(path):  # RE2 rejects escaped spaces
        return re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", path)

    def lit(path):  # a literal folder path as a case-insensitive regex
        return "{{(?i)" + esc(path) + "}}"

    def copies(paths):  # ... and their copies and archives, as blocked() reads them (DIR_TAILS): one rule a head
        heads = {}
        for path in paths:
            head, _, last = path.rpartition("/")
            heads.setdefault(head, set()).add(last)
        return ["{{(?i)" + "".join("(copy of )?" + esc(c) + COPY_TAIL + trail + "/" for c in h.split("/") if h) +
                "(copy of )?(" + "|".join(esc(x) for x in sorted(ls)) + ")" + COPY_TAIL + trail + "}}" for h, ls in sorted(heads.items())]
    wdirs = [p for p in WRITE_BLOCKED_DIRS if agents or p not in AGENT_DIRS]  # agents: the target runs agents
    def agent_rx(names):  # an agent folder and its copies, as agent_copy() reads them (write_blocked)
        return "(copy of )?(" + "|".join(esc(n) for n in sorted(names)) + ")" + AGENT_TAIL + trail

    def wlit(path):  # a write-blocked folder path: one that ends in an agent folder (.cache/agent-skills) with its copies
        head, _, last = path.rpartition("/")
        return lit(path) if last not in AGENT_NAMES else "{{(?i)" + (esc(head) + "/" if head else "") + agent_rx([last]) + "}}"
    folders = copies(BLOCKED_DIRS) + [wlit("/".join(p)) for p in wdirs if p not in AGENT_DIRS] + \
        (["{{(?i)" + agent_rx(AGENT_NAMES) + "}}"] if agents else [])
    folders += [rx(BLOCKED_COMPONENT), rx(CRED_WORDS), rx(CAMEL_WORDS, ""), rx(BLOCKED_FOLDER_NAMES), rx(BLOCKED_FILE_FOLDERS)]
    rules = ["- " + f + "/**" for f in folders]                      # 1. blocked folders, all they hold
    # ... and files named like a BLOCKED_DIRS entry: blocked() judges every component, a file's name too
    # (".config/hub" is hub's token file, a worktree's ".git" a file). code-review 2026-12-09.
    rules += ["- " + r for r in copies(BLOCKED_DIRS)]
    # 0. A folder copied by itself is the root of rclone's paths, so an entry that starts in the folder's own
    # name never matches below it (copying ".config" would carry "gh/hosts.yml"): exclude the rest of every
    # such entry, anchored at the root. QA 2026-12-09 (second review of the skill-folder change).
    # The read rules start from the source's own name (copies included), the write rules from where it lands too:
    # "restore/Roaming" into "AppData" lands as AppData/Roaming (code-review 2026-12-10).
    sparts = [hide_fold(p) for p in src.split("/") if p]
    lparts = [hide_fold(p) for p in land.split("/") if p]
    rest = sorted({("/".join(pat[k:]), d) for d, pat in [(True, tuple(d.split("/"))) for d in BLOCKED_DIRS] + [(False, p) for p in wdirs]
                   for k in range(1, len(pat)) for parts in ([sparts, lparts] if not d else [sparts])
                   if len(parts) >= k and starts_entry(parts[-k:], pat[:k])})
    rest = [copies([r])[0] if d else wlit(r) for r, d in rest]
    rules = ["- /" + r + "/**" for r in rest] + ["- /" + r for r in rest] + rules
    # Names no copy carries, folders and files, ahead of everything: control characters (as rclone shows
    # them: control pictures; blocked() hides both). Into a Windows storage also the names NTFS resolves to
    # another one, which resolve() refuses in requests: a trailing dot or space, an 8.3 short name
    # ("STARTM~1"), ":", and a backslash (Fable 2026-12-09). Inside a copied tree they would land on the real folder (".git." = ".git"). Only
    # there: elsewhere "10:30.log" or "pkg~22.04.deb" are ordinary names (code-review 2026-12-09).
    odd = ["[^/]*[\\x00-\\x1f\\x7f\\x{2400}-\\x{241f}\\x{2421}\\x{fffd}][^/]*"]  # U+FFFD: a name that is not UTF-8
    if windows:
        odd += ["[^/]*[. ]", "[^/.~]{1,6}~[0-9]{1,6}(\\.[^/.]{1,3})?", "[^/]*:[^/]*",
                "[^/]*\\\\[^/]*"]  # a backslash: a separator on Windows ("..\\Startup\\x.bat" is one name on ext4)
    rules = [r for o in odd for r in ("- {{" + o + "}}/**", "- {{" + o + "}}")] + rules
    # SKILL_DIRS found anywhere, and their copies (SKILL_COPY_DIRS: in_skill_dir)
    sk = "(?i)(" + "|".join("/".join("(copy of )?" + esc(c) + (AGENT_TAIL if k == 0 else COPY_TAIL) + trail for k, c in enumerate(p))
                            for p in SKILL_COPY_DIRS) + ")/([^/]*/)*"
    rules.append("- {{" + sk + rx(SKILL_HIDDEN_ALLOW)[len("{{(?i)"):])  # 1b. not those names in a skill folder (5b) (Fable)
    if not skill:  # (in a skill folder none of these is a doc, code or media file)
        rules.append("+ " + rx(BLOCKED_ALLOW, tail=False))           # 2. model files by exact name (no trail on "+": code-review)
    else:  # ... but at a pool's own levels, plain files (claude/added_tokens.json): files only, root-anchored
        rules += ["+ /" + "{{[^/]*}}/" * k + rx(BLOCKED_ALLOW, tail=False) for k in range(plain_levels)]
    rules += ["- " + rx(r) for r in (BLOCKED_COMPONENT, BLOCKED_FILES, WRITE_BLOCKED_FILES)]  # 3. exact names
    rules += ["- {{(?i)(" + "|".join(PTH_DIRS) + ")/[^/]*\\.pth}}"]
    rules.append("+ " + rx(SAFE_EXT, tail=False))                    # 4. code and media files
    rules += ["- " + rx(CRED_WORDS), "- " + rx(KEY_FILES), "- " + rx(CAMEL_WORDS, "")]  # 5. credential words
    # 5b. skill folders at any depth (a project's .agents/skills, claude-config/skills; copies into the NAS
    # carry them): docs, code and media came in at 4, scripts and plain docs here, the state nothing (files only)
    rules += ["+ {{" + sk + "[^/]*\\.(" + "|".join(SKILL_SH + SKILL_DOC) + ")}}",
              "+ {{" + sk + SKILL_NAMES.pattern + "}}", "- {{" + sk + "[^/]*}}"]
    if skill:  # 6. skill folders: scripts too, then nothing else ({{…}} without "**": files only, dirs are walked)
        rules += ["+ {{(?i)[^/]*\\.(" + "|".join(SKILL_SH + SKILL_DOC) + ")}}", "+ " + rx(SKILL_NAMES, tail=False)]
        rules += ["+ /" + "/".join(["{{[^/]*}}"] * k) for k in range(1, plain_levels + 1)]  # root-anchored, files only
        rules += ["- {{[^/]*}}"]
    return {"FilterRule": rules}


def trash_batch():
    return time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + secrets.token_hex(3)


# ---------------------------------------------------------------- state: audit log and jobs

DB = None
DB_LOCK = threading.Lock()


def open_db(path):
    global DB
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    DB = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    try:
        setup_db()
    except sqlite3.Error as e:  # read-only or full: start, serve reads; writes keep rows for later (Fable 2026-12-10)
        print(f"state database: {e!r}", flush=True)


DB_READY = [False]


def setup_db():
    DB.execute("PRAGMA journal_mode=WAL")
    DB.execute("CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at INTEGER, user TEXT, action TEXT, storage TEXT,"
               " path TEXT, dst_storage TEXT, dst_path TEXT, result TEXT, detail TEXT)")
    DB.execute("CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, created INTEGER, user TEXT, op TEXT, spec TEXT,"
               " state TEXT, phase TEXT, error TEXT, bytes INTEGER, total INTEGER, started INTEGER, finished INTEGER)")
    for col in ("left_out INTEGER", "left_out_min INTEGER"):  # databases from before the columns; left_out_min 1: a lower bound
        try:
            DB.execute(f"ALTER TABLE jobs ADD COLUMN {col}")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e):  # full or read-only: setup_db() is tried again (flush_loop)
                raise
    passkey_store.init(DB)
    DB_READY[0] = True


def audit(user, action, sid, rel, result, dst_sid=None, dst_rel=None, detail=None):
    def text(x):  # a name that is not valid UTF-8 must not cost the row (sqlite and the log refuse surrogates)
        return x.encode("utf-8", "backslashreplace").decode("utf-8") if isinstance(x, str) else x
    user, action, sid, rel, dst_sid, dst_rel, detail = map(text, (user, action, sid, rel, dst_sid, dst_rel, detail))
    row = {"at": int(time.time()), "user": user, "action": action, "storage": sid, "path": rel, "result": result}
    if dst_sid is not None:
        row.update(dst_storage=dst_sid, dst_path=dst_rel)
    if detail:
        row["detail"] = str(detail)[:500]
    print(json.dumps(row, ensure_ascii=False), flush=True)  # pod log too
    if DB is None:
        return
    vals = (row["at"], user, action, sid, rel, dst_sid, dst_rel, result, row.get("detail"))
    try:
        write_audit(vals)
    except Exception as e:  # noqa: BLE001 - the row is in the pod log; the database gets it later (flush_unsaved)
        print(f"audit failed: {e!r}", flush=True)  # a full disk must not cut a request off half done (Fable 2026-12-10)
        with UNSAVED_LOCK:
            if len(UNSAVED["audit"]) < 1000:
                UNSAVED["audit"].append(vals)
            else:  # in the pod log only: counted, and a row says so once the database takes rows again (Fable)
                UNSAVED["dropped"] = UNSAVED.get("dropped", 0) + 1


def write_audit(vals):
    with DB_LOCK:
        DB.execute("INSERT INTO audit(at,user,action,storage,path,dst_storage,dst_path,result,detail) VALUES(?,?,?,?,?,?,?,?,?)", vals)


def audit_view(before=None, limit=200):
    with DB_LOCK:
        rows = DB.execute("SELECT id,at,user,action,storage,path,dst_storage,dst_path,result,detail FROM audit"
                          + (" WHERE id < ?" if before else "") + " ORDER BY id DESC LIMIT ?",
                          ((before, limit) if before else (limit,))).fetchall()
    keys = ("id", "at", "user", "action", "storage", "path", "dst_storage", "dst_path", "result", "detail")
    return [dict(zip(keys, r)) for r in rows]


JOBS = {}          # id -> job dict (recent ones; the table keeps all)
JOBS_LOCK = threading.Lock()
JOBS_CHANGED = threading.Condition()
JOBS_VERSION = [0]
QUEUE = queue.Queue()
CANCEL = set()


def notify():
    with JOBS_CHANGED:
        JOBS_VERSION[0] += 1
        JOBS_CHANGED.notify_all()


def save_job(job):
    with DB_LOCK:
        DB.execute("UPDATE jobs SET state=?, phase=?, error=?, bytes=?, total=?, started=?, finished=?, left_out=?, left_out_min=?"
                   " WHERE id=?", (job["state"], job.get("phase"), job.get("error"), job.get("bytes", 0), job.get("total", 0),
                                   job.get("started"), job.get("finished"), job.get("left_out"), int(bool(job.get("left_out_min"))), job["id"]))
    notify()


def new_jobs(user, op, specs):
    """All of a request's jobs, or none (one transaction): a database error midway queued the first half."""
    now = int(time.time())
    with DB_LOCK:
        DB.execute("BEGIN")
        try:
            ids = [DB.execute("INSERT INTO jobs(created,user,op,spec,state,bytes,total) VALUES(?,?,?,?,?,0,0)",
                              (now, user, op, json.dumps(sp, ensure_ascii=False), "queued")).lastrowid for sp in specs]
            DB.execute("COMMIT")
        except BaseException:
            DB.execute("ROLLBACK")
            raise
    jobs = [{"id": i, "created": now, "user": user, "op": op, "spec": sp, "state": "queued", "bytes": 0, "total": 0}
            for i, sp in zip(ids, specs)]
    with JOBS_LOCK:
        for j in jobs:
            JOBS[j["id"]] = j
    for j in jobs:
        QUEUE.put(j["id"])
    notify()
    return jobs


def new_job(user, op, spec):
    with DB_LOCK:
        cur = DB.execute("INSERT INTO jobs(created,user,op,spec,state,bytes,total) VALUES(?,?,?,?,?,0,0)",
                         (int(time.time()), user, op, json.dumps(spec, ensure_ascii=False), "queued"))
        jid = cur.lastrowid
    job = {"id": jid, "created": int(time.time()), "user": user, "op": op, "spec": spec, "state": "queued", "bytes": 0, "total": 0}
    with JOBS_LOCK:
        JOBS[jid] = job
    QUEUE.put(jid)
    notify()
    return job


RESUME_MAX_AGE = 3 * 86400  # a job interrupted by a restart resumes if it was created within this


def load_jobs():
    """On start: show the last jobs, and queue again what a restart interrupted (rclone skips finished files)."""
    with DB_LOCK:
        rows = DB.execute("SELECT id,created,user,op,spec,state,phase,error,bytes,total,started,finished,left_out,left_out_min FROM jobs"
                          " WHERE state IN ('queued','running') OR id > (SELECT COALESCE(MAX(id), 0) - 50 FROM jobs)"
                          " ORDER BY id DESC").fetchall()  # every unfinished job, however many came after it
    for r in reversed(rows):
        job = dict(zip(("id", "created", "user", "op", "spec", "state", "phase", "error", "bytes", "total", "started", "finished",
                        "left_out", "left_out_min"), r))
        job["spec"] = json.loads(job["spec"])
        with JOBS_LOCK:
            if job["id"] in JOBS:  # a retry after a failed start: jobs made since are running already
                continue
            JOBS[job["id"]] = job
        if job["state"] == "running" and job.get("phase") == "count" and job["spec"].get("count_restarts"):
            # interrupted while listing a second time: the listing may be what restarts us (a deploy is once)
            msg = "文件服务在列出源文件夹时重启了，任务停在这里：请重新开始" + ("；目标里留着之前复制的一部分" if job.get("bytes") else "")
            job.update(state="failed", phase=None, error=msg, finished=int(time.time()))
            save_final(job)
            sp = job["spec"]
            audit(job["user"], job["op"], sp["src"]["s"], sp["src"]["p"], "failed", sp["dst"]["s"], sp["dst"]["p"], msg)
            continue
        if job["state"] == "running" and job.get("phase") == "count":
            job["spec"]["count_restarts"] = 1
            try:
                with DB_LOCK:
                    DB.execute("UPDATE jobs SET spec=? WHERE id=?", (json.dumps(job["spec"], ensure_ascii=False), job["id"]))
            except sqlite3.Error as e:  # read-only or full: start all the same (code-review 2026-12-10)
                print(f"load job {job['id']}: {e!r}", flush=True)
        if job["state"] in ("queued", "running") and job["spec"].get("cancel"):  # cancelled, then restarted (code-review)
            job.update(state="cancelled", phase=None, finished=int(time.time()),
                       error="已取消（取消后文件服务重启了：" + ("目标和来源可能各留一部分，请两边都检查）" if job["op"] == "move"
                                                         else "目标里可能留有未校验的部分副本）"))
            save_final(job)
            sp = job["spec"]
            audit(job["user"], job["op"], sp["src"]["s"], sp["src"]["p"], "cancelled", sp["dst"]["s"], sp["dst"]["p"], job["error"])
            continue
        if job["state"] in ("queued", "running") and (job.get("created") or 0) < time.time() - RESUME_MAX_AGE:
            msg = "中断太久，没有自动恢复：请重新开始"  # rows an older version left behind (code-review 2026-12-10)
            job.update(state="failed", phase=None, error=msg, finished=int(time.time()))
            save_final(job)
            sp = job["spec"]
            audit(job["user"], job["op"], sp["src"]["s"], sp["src"]["p"], "failed", sp["dst"]["s"], sp["dst"]["p"], msg)
            continue
        if job["state"] in ("queued", "running"):
            job.update(state="queued", phase=None, resumed=True)
            save_final(job)  # a second restart before a worker takes it finds it queued, not "running" (Fable)
            QUEUE.put(job["id"])
    JOBS_LOADED[0] = True


JOBS_LOADED = [False]  # load_jobs() has run; flush_loop tries again after a start the database refused (Fable)
FAILED_SHOWN_S = 86400  # failed and cancelled jobs leave the list after a day (user, 2026-11-08); 操作日志 keeps them


def jobs_view(now=None):
    cutoff = (now or time.time()) - FAILED_SHOWN_S
    with JOBS_LOCK:
        items = sorted((j for j in JOBS.values() if j.get("state") not in ("failed", "cancelled")
                        or (j.get("finished") or j.get("created") or 0) >= cutoff),
                       key=lambda j: (j.get("state") not in ("running", "queued"), -j["id"]))[:40]  # active first (code-review)
        return [{k: j.get(k) for k in ("id", "created", "user", "op", "state", "phase", "error", "bytes", "total", "speed",
                                       "eta", "current", "started", "finished", "spec", "left_out", "left_out_min")} for j in items]


def job_worker():
    while True:
        jid = QUEUE.get()
        try:
            run_job(jid)
        except Exception as e:  # noqa: BLE001 - a full disk made audit() raise and the worker ended (code-review)
            print(f"job worker: job {jid}: {e!r}", flush=True)


def no_roots(msg):
    """msg without any storage's host path (an OSError or rclone names "/home/debian/…/x")."""
    for st in sorted(STORAGES.values(), key=lambda x: -len(x.get("root") or "")):
        root = (st.get("root") or "").rstrip("/")
        if len(root) > 1:
            msg = msg.replace(root + "/", "").replace(root, "")
    return msg


def without_roots(msg, sp):
    """An rclone error names the host path ("mkdir /home/debian/…/proj/x: not a directory"): the storage-relative
    part only, as everything else filehub shows (Fable 2026-12-10)."""
    for side in ("src", "dst"):
        root = ((STORAGES.get(sp[side]["s"]) or {}).get("root") or "").rstrip("/")
        if len(root) > 1:
            msg = msg.replace(root + "/", "").replace(root, "")
    return msg


UNSAVED = {"jobs": {}, "audit": [], "dropped": 0}  # what a database error kept from being written; written on the next success
UNSAVED_LOCK = threading.Lock()


def audit_quiet(*a, **k):
    """audit() never raises a database error any more (it keeps the row for flush_unsaved); this name stays for
    the job code, which must not end on any error."""
    try:
        audit(*a, **k)
    except Exception as e:  # noqa: BLE001
        print(f"audit failed: {e!r}", flush=True)


def save_final(job):
    """A job's last save: kept for later if it fails, or the next start would run a finished job again (Fable)."""
    try:
        save_job(job)
    except Exception as e:  # noqa: BLE001
        print(f"save job {job['id']} failed: {e!r}", flush=True)
        with UNSAVED_LOCK:
            UNSAVED["jobs"][job["id"]] = job
        notify()  # the page shows the state all the same


def flush_unsaved():
    """Write what was kept back, by one worker at a time: the lists are taken out under the lock, and what still
    fails goes back in order (two workers flushing at once wrote rows twice and lost a job: code-review)."""
    with UNSAVED_LOCK:
        jobs, rows, dropped = UNSAVED["jobs"], UNSAVED["audit"], UNSAVED.get("dropped", 0)
        UNSAVED["jobs"], UNSAVED["audit"], UNSAVED["dropped"] = {}, [], 0
    if dropped:
        rows = rows + [(int(time.time()), "filehub", "audit", "", "", None, None, "failed",
                        f"{dropped} 条操作记录只在 pod 日志里（数据库当时写不进去）")]
    left_jobs, left_rows = {}, []
    for jid, job in jobs.items():
        try:
            save_job(job)
        except Exception:  # noqa: BLE001 - still failing: after the next job
            left_jobs[jid] = job
    for vals in rows:  # as kept, with the time they happened
        if left_rows:  # keep the order after the first failure
            left_rows.append(vals)
            continue
        try:
            write_audit(vals)
        except Exception:  # noqa: BLE001
            left_rows.append(vals)
    with UNSAVED_LOCK:
        for jid, job in left_jobs.items():
            UNSAVED["jobs"].setdefault(jid, job)
        if dropped and left_rows and left_rows[-1][2] == "audit" and left_rows[-1][1] == "filehub":
            left_rows.pop()  # the count goes back as a count
            UNSAVED["dropped"] = UNSAVED.get("dropped", 0) + dropped
        UNSAVED["audit"][:0] = left_rows


def run_job(jid):
    try:
        flush_unsaved()
    except Exception as e:  # noqa: BLE001 - the job runs all the same
        print(f"flush failed: {e!r}", flush=True)
    if True:
        job = JOBS.get(jid)
        with JOBS_LOCK:  # against /cancel: a job cancelled while queued never starts (Fable 2026-12-10)
            state = job["state"] if job else None
            if state == "queued":
                job.update(state="cancelled", finished=int(time.time())) if jid in CANCEL else \
                    job.update(state="running", started=int(time.time()), error=None)
        if state != "queued" or job["state"] == "cancelled":
            CANCEL.discard(jid)
            if state == "queued":
                save_final(job)
            return
        sp = job["spec"]
        try:
            save_job(job)
        except Exception as e:  # noqa: BLE001 - not started: failed, so cancel and the busy paths do not hang (code-review)
            with JOBS_LOCK:
                job.update(state="failed", error="任务状态写不进数据库（磁盘满？），没有开始：请稍后重新开始",
                           finished=int(time.time()))
            CANCEL.discard(jid)
            print(f"job {jid} not started: {e!r}", flush=True)
            save_final(job)
            audit_quiet(job["user"], job["op"], sp["src"]["s"], sp["src"]["p"], "failed", sp["dst"]["s"], sp["dst"]["p"], job["error"])
            return
        try:
            run_transfer(job)
            job.update(state="done", phase=None, current=None, speed=None, eta=None)
            audit_quiet(job["user"], job["op"], sp["src"]["s"], sp["src"]["p"], "ok", sp["dst"]["s"], sp["dst"]["p"], left_out_note(job))
            name = posixpath.basename(sp["src"]["p"])
            index_refresh(STORAGES[sp["dst"]["s"]], (sp["dst"]["p"] + "/" + name).lstrip("/"))
            if job["op"] == "move":
                index_forget(STORAGES[sp["src"]["s"]], sp["src"]["p"])
        except Cancelled:
            removed = drop_unverified_target(job)
            msg = ("已取消，目标里未校验的副本已移到回收站（30 天后清理）" if removed else
                   "已取消，但目标里未校验的副本没能移到回收站，还留在目标位置" if removed is None else None)
            if backup_there(job):
                msg = (msg or "已取消") + f"；已被覆盖的旧文件在回收站 {job['backup']}"
            job.update(state="cancelled", phase=None, current=None, speed=None, eta=None, error=msg)
            audit_quiet(job["user"], job["op"], sp["src"]["s"], sp["src"]["p"], "cancelled", sp["dst"]["s"], sp["dst"]["p"], msg)
        except Exception as e:  # noqa: BLE001 - every failure ends the job with a message, not the worker
            msg = without_roots(str(e), sp)[:400] or e.__class__.__name__
            if backup_there(job):
                msg += f"；已被覆盖的旧文件在回收站 {job['backup']}"
            job.update(state="failed", error=msg, current=None, speed=None, eta=None)
            audit_quiet(job["user"], job["op"], sp["src"]["s"], sp["src"]["p"], "failed", sp["dst"]["s"], sp["dst"]["p"], msg)
        finally:
            CANCEL.discard(jid)
            job["finished"] = int(time.time())
            forget(sp["src"]["s"])
            forget(sp["dst"]["s"])
            save_final(job)


class Cancelled(Exception):
    pass


def backup_there(job):
    """Did the overwrite put anything in its trash batch? (Fable 2026-12-10: the note named a folder never made.)"""
    if not job.get("backup"):
        return False
    try:
        return kind_or_none(STORAGES[job["spec"]["dst"]["s"]], job["backup"]) == "dir"
    except Exception:  # noqa: BLE001 - cannot tell: say nothing rather than point at nothing
        return False


def drop_unverified_target(job):
    """After a cancel: move the copy this job created to the trash (the source is untouched at that point),
    audited with where it went. Not deleted: nothing filehub can check tells the job's files from what someone
    put there meanwhile (a check by name and size deleted foreign files: Fable 2026-12-10), so the space comes
    back after TRASH_DAYS (code-review 2026-12-10 asked for it at once: accepted, see develop.md). "trash" if
    something was moved, False if there was nothing to move, None if the move failed (audited; the job says the
    copy is still there). Never touches a target that existed before the job or once a move began deleting its
    source."""
    if not job.get("created_target"):
        return False
    sp = job["spec"]
    try:
        s2, dst_dir = resolve_write(sp["dst"]["s"], sp["dst"]["p"])
        name = posixpath.basename(sp["src"]["p"])
        dst = (dst_dir + "/" + name).lstrip("/")
        if kind_or_none(s2, dst) is None:
            return False
        moved = move_to_trash(s2, dst, trash_batch())
    except Exception as e:  # noqa: BLE001 - the job is cancelled either way; it says what is left
        print(f"cancel cleanup job {job['id']}: {e}", flush=True)
        audit_quiet(job.get("user"), "trash", sp["dst"]["s"], (sp["dst"]["p"] + "/" + posixpath.basename(sp["src"]["p"])).lstrip("/"),
                    "failed", detail=f"cancelled job {job['id']}: {e}")
        return None
    audit_quiet(job.get("user"), "trash", s2["id"], dst, "ok", s2["id"], moved, f"cancelled job {job['id']}")
    try:
        index_forget(s2, dst)
    except Exception as e:  # noqa: BLE001 - the search index catches up at night
        print(f"cancel cleanup job {job['id']}: index: {e}", flush=True)
    return "trash"


def rc_job(job, phase, method, args):
    """Run one rclone call as an async job, following its progress until it ends."""
    group = f"fh-{job['id']}-{phase}"
    job["phase"] = phase
    save_job(job)
    jid = rc(method, {**args, "_async": True, "_group": group})["jobid"]
    last = 0
    try:
        while True:
            if job["id"] in CANCEL:
                try:
                    rc("job/stop", {"jobid": jid})
                    for _ in range(60):  # wait until rclone has really stopped writing (up to 30 s)
                        if rc("job/status", {"jobid": jid}).get("finished"):
                            break
                        time.sleep(0.5)
                except IOError:
                    pass
                raise Cancelled
            st = rc("job/status", {"jobid": jid})
            stats = rc("core/stats", {"group": group})
            if phase == "copy":
                job.update(bytes=stats.get("bytes") or 0, total=max(stats.get("totalBytes") or 0, stats.get("bytes") or 0),
                           speed=int(stats.get("speed") or 0), eta=stats.get("eta"))
            job["current"] = ((stats.get("transferring") or [{}])[0].get("name")) or None
            if time.time() - last > 0.9:
                notify()
                last = time.time()
            if st.get("finished"):
                if not st.get("success"):
                    raise IOError(st.get("error") or "rclone failed")
                return st.get("output") or {}
            time.sleep(1)
    finally:
        try:
            rc("core/stats-delete", {"group": group})
        except IOError:
            pass


def check_cancel(job):
    if job and job["id"] in CANCEL:
        raise Cancelled


def file_digest(s, rel, job=None):
    """sha256 of a file, read through rclone's HTTP serving (SFTP) or directly (local). Stops with
    Cancelled as soon as the job is cancelled (QA #4: a long verify used to ignore cancel)."""
    h = hashlib.sha256()
    if s["type"] == "local":
        f = open_regular(s, rel)  # no link on the way, and a FIFO does not block the job thread
    else:
        fs, path = remote(s, rel)
        f = urllib.request.urlopen(f"{RC}/[{urllib.parse.quote(fs, safe='')}]/{urllib.parse.quote(path)}", timeout=120)
    with f:
        while True:
            check_cancel(job)
            buf = f.read(1 << 20)
            if not buf:
                return h.hexdigest()
            h.update(buf)


def same_storage_rename(s, src, dst, is_dir):
    """Rename within one storage (server side; nothing is copied). dst must not exist."""
    if s["type"] != "local" and case_insensitive(s) and src != dst and posixpath.dirname(src) == posixpath.dirname(dst) \
            and disk_key(posixpath.basename(src)) == disk_key(posixpath.basename(dst)):
        # Only the case (or normalisation) changes. On a case-insensitive disk rclone finds src when it looks
        # for dst, takes it for an up-to-date copy and deletes src: the only copy (code-review 2026-12-09).
        tmp = (posixpath.dirname(src) + "/filehub-rename-" + secrets.token_hex(6)).lstrip("/")
        if is_dir and exposes_blocked(s, src, tmp):  # ".config" -> tmp would turn ".config/gh" into "tmp/gh" (Fable)
            raise Refused("只改大小写的改名要经过一个临时名，会让这个文件夹里受保护的内容露出来：请在主机上改")
        try:
            same_storage_rename(s, src, tmp, is_dir)
            forget(s["id"])
            same_storage_rename(s, tmp, dst, is_dir)
        except Exception as e:  # noqa: BLE001 - put it back, or say where it is
            forget(s["id"])
            try:
                left = kind_of(s, tmp)
            except Exception:  # noqa: BLE001 - cannot tell: say where it may be
                raise IOError(f"改名可能只完成了一半：请查看 {posixpath.basename(tmp)}（{str(e)[:200]}）") from None
            if left is None:  # nothing under the temporary name: done if the new name is there, else untouched
                try:
                    if kind_of(s, dst) is not None and kind_of(s, src) is None:
                        return
                except Exception:  # noqa: BLE001 - cannot tell: the first error stands
                    pass
                raise
            try:
                same_storage_rename(s, tmp, src, is_dir)
            except Exception:  # noqa: BLE001
                raise IOError(f"改名只完成了一半：现在叫 {posixpath.basename(tmp)}（{str(e)[:200]}）") from None
            raise IOError(f"改名没有完成，名字没有变（{str(e)[:200]}）") from None
        return
    if s["type"] == "local":
        a, b = os.path.join(s["root"], src), os.path.join(s["root"], dst)
        os.makedirs(os.path.dirname(b), exist_ok=True)
        if os.path.lexists(b) and os.lstat(b).st_ino != os.lstat(a).st_ino:  # same inode: a case-only rename
            raise Conflict([posixpath.basename(dst)])
        os.rename(a, b)
        return
    if is_dir:  # no filter, so rclone uses the server's rename for the whole directory
        rc("sync/move", {"srcFs": fs_of(s, src), "dstFs": fs_of(s, dst), "deleteEmptySrcDirs": True}, timeout=600)
        forget(s["id"])
        if kind_of(s, src) == "dir":  # left behind only if rclone had to move file by file
            rc("operations/rmdir", {"fs": fs_of(s, posixpath.dirname(src)), "remote": posixpath.basename(src)}, timeout=60)
    else:
        rc("operations/movefile", {"srcFs": fs_of(s, posixpath.dirname(src)), "srcRemote": posixpath.basename(src),
                                   "dstFs": fs_of(s, posixpath.dirname(dst)), "dstRemote": posixpath.basename(dst)}, timeout=600)


LEFT_OUT_DIRS = 5000  # folders a copy lists one by one to count what it leaves behind; more: no count
LEFT_OUT_SECONDS = 60  # and for at most this long (a home over Tailscale takes a second or more per folder)


def glob_literal(path):
    """A path as an rclone glob that matches only itself."""
    return "".join("\\" + c if c in "\\*?[]{}" else c for c in path)


def denied_folders(log, dirs):
    """The folders rclone's error lines say it may not open (permission denied), or None when any line is
    something else or names no folder the listing showed. --use-json-log gives the folder as "object": the
    text form "ERROR : a: b: …" cannot tell "a" from "a: b" (Fable 2026-12-09)."""
    out = set()
    for line in log.split("\n"):  # not splitlines(): U+0085 in a folder name is not a line end (code-review)
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except ValueError:
            return None
        obj = e.get("object") if isinstance(e, dict) else None
        if not isinstance(obj, str) or obj not in dirs or e.get("objectType") != "string" or e.get("level") != "error":
            return None
        words = re.sub(r'"(?:[^"\\]|\\.)*"', '""', str(e.get("msg", "")))  # not a quoted name
        if not re.search(r"permission denied", words, re.I):
            return None
        out.add(obj)
    return out or None


def kept_entries(job, s, rel, flt):
    """(path, is_dir) for what the filter keeps below rel, streamed from `rclone lsjson -R` with the rcd's
    options (an rc listing is one JSON document: 600k files took 1.4 GB in rclone; Fable 2026-12-09). A
    folder rclone may not open (permission denied: a docker volume owned by another user) comes again at the
    end as (path, None): the copy could not read it either, so it is left out and counted. Any other listing
    error fails the job. A cancel stops rclone at once, also while it prints nothing (code-review 2026-12-09)."""
    cmd = [RCLONE, "--config", RCLONE_CONF, "--skip-links", "--contimeout", "8s", "--timeout", "60s",
           "--log-level", "ERROR", "--use-json-log", "--cache-dir", "/tmp/rclone-cache", "lsjson", "-R", "--no-modtime", "--no-mimetype"]
    cmd += ["--filter=" + r for r in flt["FilterRule"]] + [fs_of(s, rel)]
    dirs = set()
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err)
        done = threading.Event()

        def watch():  # rclone can be silent for minutes (a sleeping host, one huge folder)
            while not done.wait(0.5):
                if job["id"] in CANCEL:
                    p.kill()
                    return
        threading.Thread(target=watch, daemon=True).start()
        try:
            for raw in p.stdout:
                line = raw.decode("utf-8", "replace").strip().rstrip(",")
                if line in ("", "[", "]"):
                    continue
                check_cancel(job)
                e = json.loads(line)
                if e.get("IsDir"):
                    dirs.add(e["Path"])
                yield e["Path"], bool(e.get("IsDir"))
            p.wait()
        finally:
            done.set()
            if p.poll() is None:
                p.kill()
                p.wait()
        check_cancel(job)
        if p.returncode:
            err.seek(0)
            log = err.read().decode("utf-8", "replace")
            denied = denied_folders(log, dirs)
            if denied is None:  # copy nothing rather than skip the check below an unlisted folder
                raise IOError("列出源文件夹失败：" + log.strip()[-300:])
            for d in sorted(denied):
                yield d, None


def target_entries(s2, where, cache):
    """A merge target's folder: ({name: is_dir} of real entries, names of links and other entries rclone skips),
    or None when where is not a real folder there (rclone creates it; nothing below it is a link). Cached."""
    if where not in cache:
        if s2["type"] == "local":
            path = os.path.join(s2["root"], where)
            try:
                if not stat.S_ISDIR(os.lstat(path).st_mode):
                    cache[where] = None
                else:
                    real, links = {}, set()
                    for n in os.listdir(path):
                        try:
                            m = os.lstat(os.path.join(path, n)).st_mode
                        except FileNotFoundError:  # gone meanwhile (a temp file): only this name (code-review)
                            continue
                        if stat.S_ISDIR(m) or stat.S_ISREG(m):
                            real[n] = stat.S_ISDIR(m)
                        else:
                            links.add(n)
                    cache[where] = (real, links)
            except (FileNotFoundError, NotADirectoryError):
                cache[where] = None
        else:
            try:
                real = real_entries(s2, where, fresh=True)
            except FileNotFoundError:
                cache[where] = None
            except Exception:  # noqa: BLE001 - once per folder, not once per entry (Fable 2026-12-10)
                cache[where] = False
            else:
                try:
                    cache[where] = (real, set(sftp_links(s2, where)))
                except Exception:  # noqa: BLE001
                    cache[where] = False
    return cache[where]


def lands_on_link(into, p, cache):
    """A merge into an existing folder: would the source entry p land on a link in the target (or on something
    else rclone skips)? rclone lists the target without links, so it would create p through the link and write
    wherever it points: "conf -> ~/.ssh" (code-review 2026-12-10). A listing that fails counts as yes."""
    s2, dst = into
    parent, name = posixpath.split(p)
    where = "/".join(x for x in (dst, parent) if x)
    try:
        got = target_entries(s2, where, cache)
    except Exception:  # noqa: BLE001 - leave it out rather than guess
        cache[where] = got = False
    if got is False:  # the listing failed: leave it out rather than guess
        return True
    if got is None:
        return False
    keys = cache.get(("keys", where))
    if keys is None:  # once a folder, not once an entry (code-review 2026-12-10)
        same = same_name_key(s2)
        keys = cache[("keys", where)] = ({same(n) for n in got[0]}, {same(n) for n in got[1]}, same)
    real, links, same = keys
    if same(name) not in real:  # not there (in any spelling): nothing to list below
        cache.setdefault(f"{where}/{name}".lstrip("/"), None)
    return same(name) in links


def lands_on_hidden(into, p, seen):
    """A merge into an existing folder: would the source entry p land on a protected entry spelled
    differently? On a case-insensitive disk (APFS, NTFS) "sshkeys" is the hidden "sshKeys", and rclone, which
    compares names exactly, would write into it. Only names a case-sensitive rule can tell apart
    (CAMEL_HINT); seen caches the target's listings. A listing that fails counts as yes (code-review 2026-12-09)."""
    s2, dst = into
    parent, name = posixpath.split(p)
    if not CAMEL_HINT.search(fold(name)) or not case_insensitive(s2):  # on ext4 a twin is another entry (code-review)
        return False
    where = "/".join(x for x in (dst, parent) if x)
    if where not in seen:
        try:
            names = listing_or_none(s2, where, dirs_only=False) or []
        except Exception:  # noqa: BLE001 - leave it out rather than guess
            seen[where] = None
        else:  # by disk_key, once a folder (code-review 2026-12-10)
            seen[where] = {}
            for n in names:
                if CAMEL_HINT.search(fold(n)):
                    seen[where].setdefault(disk_key(n), []).append(n)
    by_key = seen[where]
    if by_key is None:
        return True
    home, pool = is_home(s2), is_pool(s2)
    return any(n != name and (blocked(f"{where}/{n}".lstrip("/"), True, home, pool) or blocked(f"{where}/{n}".lstrip("/"), False, home, pool))
               for n in by_key.get(disk_key(name), []))


def tighten_filter(job, s, rel, flt, into=None, land=None):
    """Before a folder copy. rclone's rules are RE2, which does no NFKC ("ｔｏｋｅｎ.txt", "API\u00a0Key.txt"
    pass them though blocked() hides them). So go through what the filter keeps, ask blocked() about each,
    and put a root-anchored exclude for every one it hides in front of the rules (a snapshot: what appears
    during the copy meets the static rules only; on the target blocked() hides it all the same). Folders
    rclone may not open are left out too, and with into (storage, path of a target folder that exists)
    entries that would land on a protected twin (lands_on_hidden) or
    entries that would land on a link in it (lands_on_link). Also count what the copy leaves behind:
    entries of the kept folders that are not kept (a folder counts once; nothing below it is listed), within
    LEFT_OUT_SECONDS. land (storage, path the folder lands at): entries that would land on a write-blocked path
    (a Startup folder that appeared in the source after the plan: code-review 2026-12-10).
    Returns (filter, count, at_least): without a full count, the entries it excluded itself
    (unreadable or hidden) as a lower bound, or None (code-review and Fable 2026-12-09)."""
    job["phase"] = "count"
    save_job(job)
    home, pool = is_home(s), is_pool(s)
    extra, cut, children, seen, known, tcache = [], set(), {"": set()}, {}, 0, {}
    for p, d in kept_entries(job, s, rel, flt):
        anc = p.split("/")
        if any("/".join(anc[:k]) in cut for k in range(1, len(anc))):
            continue
        if d is None:  # a folder rclone may not open (listed before as kept): out, and counted as left behind
            extra += [f"- /{glob_literal(p)}/**", f"- /{glob_literal(p)}"]
            cut.add(p)
            known += 1
            if children is not None:
                children.get(posixpath.dirname(p), set()).discard(posixpath.basename(p))
                children.pop(p, None)
            continue
        if blocked(f"{rel}/{p}" if rel else p, is_dir=d, home=home, pool=pool) or name_only(p, d) or \
                (land and runs_agents(land[0]) and write_blocked(f"{land[1]}/{p}")) or \
                (into and (lands_on_hidden(into, p, seen) or lands_on_link(into, p, tcache))):
            extra += [f"- /{glob_literal(p)}/**", f"- /{glob_literal(p)}"] if d else [f"- /{glob_literal(p)}"]
            if d:
                cut.add(p)
            known += 1
            continue
        if children is not None:
            parent, name = posixpath.split(p)
            children.setdefault(parent, set()).add(name)
            if d:
                children.setdefault(p, set())
            if len(children) > LEFT_OUT_DIRS:
                children = None  # too many folders to count one by one; the check above goes on
    if extra:
        flt = {**flt, "FilterRule": extra + flt["FilterRule"]}
    if children is None:
        return flt, known or None, True
    left, t0, partial = 0, time.monotonic(), False
    for d, names in children.items():
        check_cancel(job)
        if time.monotonic() - t0 > LEFT_OUT_SECONDS:
            return flt, max(left, known) or None, True  # the excludes are complete; only the count is given up
        fs, path = remote(s, f"{rel}/{d}".strip("/"))
        try:
            got = rc("operations/list", {"fs": fs, "remote": path, "opt": {"noModTime": True, "noMimeType": True}}, timeout=120)
        except IOError:
            partial = True  # this folder's count is lost; the rest is a lower bound
            continue
        left += sum(1 for e in got.get("list") or [] if posixpath.basename(e["Path"]) not in names)
    return flt, max(left, known) or (None if partial else 0), partial


def left_out_note(job):
    n = job.get("left_out")
    if not n:  # nothing, or not counted (too many folders): then say it may be so
        return f"可能有项目{'留在原处' if job['op'] == 'move' else '没有复制'}（受保护、读不了，或目标不支持的名字）：没有统计完（文件夹太多、太慢或读取失败）" \
            if job.get("left_out_min") else None
    return f"{'至少 ' if job.get('left_out_min') else ''}{n} 项{'留在原处' if job['op'] == 'move' else '没有复制'}（受保护、读不了，或目标不支持的名字）"


def run_transfer(job):
    sp = job["spec"]
    s1, src = resolve(sp["src"]["s"], sp["src"]["p"], is_dir=sp["dir"])  # the kind it was planned with (a resumed
    s2, dst_dir = resolve_write(sp["dst"]["s"], sp["dst"]["p"], is_dir=True)  # move's source is gone)
    if job["op"] == "move":
        resolve_write(sp["src"]["s"], sp["src"]["p"], "源", allow_trash=True, is_dir=sp["dir"])
    name = posixpath.basename(src)
    dst = (dst_dir + "/" + name).lstrip("/")
    is_dir = sp["dir"]
    if job.get("resumed") and job["op"] == "move" and kind_of(s1, src) is None and kind_of(s2, dst):
        return  # moved before the restart; only the job's state was not saved
    check_no_links(s1, src, want_dir=is_dir)
    back = job["op"] == "move" and s1["id"] == s2["id"] and trash_origin(s1, src) == dst  # put back where it was (as planned)
    if (put_back_blocked(dst) or (write_blocked(dst) and clash(s2, dst)) if back  # a rename only, no merge into one (Fable)
            else write_blocked(dst) or forms_write_blocked(s1, src, dst)):
        raise WriteBlocked(write_msg(dst))
    if exposes_blocked(s1, src, dst):
        raise Refused(EXPOSE_MSG)
    check_no_links(s2, dst_dir, want_dir=True)
    if blocked(dst, is_dir, home=is_home(s2), pool=is_pool(s2)):
        raise Blocked("blocked path")
    existing = clash(s2, dst)
    # A cancel before the source is touched removes a target this job created (QA: a cancelled copy left a
    # complete but unverified file, and a retry then said it already exists). Decided when the copy starts:
    # a folder copy lists its source first, and a target that appears meanwhile is not ours (code-review 2026-12-09).
    job["created_target"] = False
    if existing and existing != ("dir" if is_dir else "file"):
        raise Refused("目标已存在同名的" + ("文件" if existing == "file" else "文件夹"))
    if existing == "file" and not sp.get("overwrite"):
        if job.get("resumed") and file_digest(s1, src, job) == file_digest(s2, dst, job):
            if job["op"] == "move":
                rc("operations/deletefile", {"fs": fs_of(s1, posixpath.dirname(src)), "remote": name}, timeout=120)
            return  # copied before the restart; only the job's state was not saved
        raise Refused(f"目标已存在：{name}（没有确认覆盖）")
    # Without overwrite, rclone runs with IgnoreExisting: a folder that appeared meanwhile, or a partial
    # copy from before a restart, is completed but no existing file is ever replaced (verify then fails
    # if one differs, and a move keeps its source).
    sftp = "sftp" in (s1["type"], s2["type"])
    if job["op"] == "move" and s1["id"] == s2["id"] and not existing:
        job["created_target"] = False  # a rename: the target is the only copy
        job["phase"] = "rename"
        save_job(job)
        same_storage_rename(s1, src, dst, is_dir)
        return
    batch = trash_batch()
    cfg = {} if sp.get("overwrite") else {"IgnoreExisting": True}
    if sp.get("overwrite"):  # whatever an overwrite replaces goes to the trash, at its own path
        check_trash_folder(s2, batch)  # not through a link named .trash (Fable 2026-12-10)
        job["backup"] = f"{TRASH}/{batch}"  # a cancel or failure says where replaced files went (code-review 2026-12-10)
        cfg["BackupDir"] = fs_of(s2, f"{TRASH}/{batch}/{dst if is_dir else dst_dir}".rstrip("/"))
    if is_dir:
        parts = [p for p in src.split("/") if p]
        skill = in_skill_dir(parts, any_case=True, anywhere=True)  # a pool's own folders ("claude/") hold plain files
        flt = rclone_filter(skill=skill or is_pool(s1), src=src, windows=is_windows(s2),
                            plain_levels=0 if skill or not is_pool(s1) else max(0, 2 - len(parts)), agents=runs_agents(s2), land=dst)
        flt, job["left_out"], job["left_out_min"] = tighten_filter(job, s1, src, flt, into=(s2, dst) if existing else None,
                                                                   land=(s2, dst))
        if sp.pop("count_restarts", None):  # this count finished: a later restart starts afresh (Fable 2026-12-09)
            with DB_LOCK:
                DB.execute("UPDATE jobs SET spec=? WHERE id=?", (json.dumps(sp, ensure_ascii=False), job["id"]))
        now = clash(s2, dst)
        if now and now != "dir":
            raise Refused("目标已存在同名的文件")
        if now and not existing:  # appeared while the source was listed: lands_on_hidden() never saw it
            raise Refused("准备复制时目标位置出现了同名文件夹：请重新开始")
        job["created_target"] = now is None
        rc_job(job, "copy", "sync/copy", {"srcFs": fs_of(s1, src), "dstFs": fs_of(s2, dst), "createEmptySrcDirs": True,
                                          "_filter": flt, "_config": cfg})
        out = rc_job(job, "verify", "operations/check", {"srcFs": fs_of(s1, src), "dstFs": fs_of(s2, dst), "oneWay": True,
                                                         "download": sftp, "_filter": flt})
        bad = len(out.get("differ") or []) + len(out.get("missingOnDst") or []) + len(out.get("error") or [])
        if bad or out.get("success") is False:
            raise IOError(f"校验失败：{bad} 个文件不一致")
        if job["op"] == "move":  # verified: every file is on the target, so rclone only deletes the source copies
            check_cancel(job)
            job["created_target"] = False  # from here the target may hold the only copy
            rc_job(job, "cleanup", "sync/move", {"srcFs": fs_of(s1, src), "dstFs": fs_of(s2, dst), "deleteEmptySrcDirs": True,
                                                 "_filter": flt})
            if s1["type"] == "local":
                try:
                    os.rmdir(os.path.join(s1["root"], src))
                except OSError:
                    pass  # protected files stay behind
            else:
                try:
                    rc("operations/rmdir", {"fs": fs_of(s1, posixpath.dirname(src)), "remote": name})
                except IOError:
                    pass
        return
    job["created_target"] = existing is None
    rc_job(job, "copy", "operations/copyfile", {"srcFs": fs_of(s1, posixpath.dirname(src)), "srcRemote": name,
                                                "dstFs": fs_of(s2, dst_dir), "dstRemote": name, "_config": cfg})
    if sftp:  # no common hash: compare the bytes (local to local was hash-checked by rclone)
        job["phase"] = "verify"
        save_job(job)
        if file_digest(s1, src, job) != file_digest(s2, dst, job):
            raise IOError("校验失败：内容不一致")
    if job["op"] == "move":
        check_cancel(job)  # last point a cancel keeps the source
        job["created_target"] = False  # from here the target may hold the only copy
        job["phase"] = "cleanup"
        save_job(job)
        rc("operations/deletefile", {"fs": fs_of(s1, posixpath.dirname(src)), "remote": name}, timeout=120)


# ---------------------------------------------------------------- writes: requests

def name_only(rel, is_dir):
    """A file named like a hidden folder or a folder named like a key file (refuse_name_only)."""
    name = posixpath.basename(rel)
    return bool((not is_dir and (BLOCKED_FOLDER_NAMES.match(name) or BLOCKED_FOLDER_NAMES.match(hide_fold(name)))) or
                (is_dir and (KEY_FILES.match(name) or KEY_FILES.match(hide_fold(name)))))


def refuse_name_only(rel, k):
    """A file named like a hidden folder ("env.d", "kubeconfigs") or a folder named like a key file
    ("kubeconfig-templates/", "github_id_rsa/"): a copy or move of it would meet a hidden entry of that name
    and say so (Fable 2026-12-10), so neither is copied, moved or deleted (a delete would be one-way: the way
    back is a move). By the name alone, so the answer says nothing about the target. Inside a copied folder
    such entries are left out (tighten_filter), so a merge says nothing either. Left: a model file
    ("added_tokens.json") copied next to a hidden folder of that name, which nobody makes."""
    if k in ("file", "dir") and name_only(rel, k == "dir"):
        raise Refused(f"{posixpath.basename(rel)}：名字像凭据文件或文件夹，不能复制、移动或删除：请先改名")


PLAN_LOCK = threading.Lock()
BUSY_MSG = "已有任务在使用 {} 或它所在的位置：等它完成后再试"  # one plan at a time: the busy check and the new jobs belong together


def target_of(sp):
    return (sp["dst"]["p"] + "/" + posixpath.basename(sp["src"]["p"])).strip("/")


def bkey(sid, path):
    """A path as its storage tells paths apart (same_name_key)."""
    return same_name_key(STORAGES.get(sid) or {})(path)


def busy_targets():
    """(mode, storage, bkey(path)) of every queued or running job: "w" for its target and a move's source,
    "r" for a copy's source (code-review 2026-12-10)."""
    out = set()
    with JOBS_LOCK:
        for held in HELD.values():
            out |= held
        for j in JOBS.values():
            if j.get("state") in ("queued", "running"):
                sp = j["spec"]
                out.add(("w", sp["dst"]["s"], bkey(sp["dst"]["s"], target_of(sp))))
                out.add(("w" if j.get("op") == "move" else "r", sp["src"]["s"], bkey(sp["src"]["s"], sp["src"]["p"])))
    return out


def busy_at(busy, sid, key, mode="w"):
    """A job uses a path at, above or below this one, and one of the two writes: a cancel trashes the target its
    job created (Fable), and a folder moved or renamed while a copy writes it splits the copy (code-review)."""
    return any(b_sid == sid and "w" in (m, mode) and (b == key or b.startswith(key + "/") or key.startswith(b + "/"))
               for m, b_sid, b in busy)


HELD = {}  # token -> busy entries of a rename, delete, mkdir or upload in progress (JOBS_LOCK)


@contextlib.contextmanager
def holding(paths):
    """Rename, delete, mkdir, upload: check (storage, path) pairs against the busy paths and hold them, as written, until
    done. Checked and taken under PLAN_LOCK, so no plan slips in between (Fable 2026-12-10)."""
    entries = {("w", s["id"], bkey(s["id"], rel)) for s, rel in paths}
    with PLAN_LOCK:
        busy = busy_targets()
        for s, rel in paths:
            if busy_at(busy, s["id"], bkey(s["id"], rel)):
                e = Refused(f"有任务正在使用 {posixpath.basename(rel)}：等它完成后再试")
                e.item = (s["id"], rel)  # the audit row names this one (Fable 2026-12-10)
                raise e
        token = object()
        with JOBS_LOCK:
            HELD[token] = entries
    try:
        yield
    finally:
        with JOBS_LOCK:
            HELD.pop(token, None)


def plan_transfer(user, body):
    """Check a copy/move request and queue one job per item. Raises Refused or Conflict (nothing queued).
    The checks list folders (slow over SFTP) without a lock; the busy check is made again under PLAN_LOCK with
    the new jobs, so two plans for one target cannot both pass, and one slow plan holds up no other
    (code-review 2026-12-10)."""
    op, plans = _plan_transfer(user, body)
    with PLAN_LOCK:
        busy = busy_targets()
        for p in plans:
            tk, sk, sm = bkey(p["dst"]["s"], target_of(p)), bkey(p["src"]["s"], p["src"]["p"]), "w" if op == "move" else "r"
            if busy_at(busy, p["dst"]["s"], tk) or busy_at(busy, p["src"]["s"], sk, sm):
                e = Refused(BUSY_MSG.format(posixpath.basename(p["src"]["p"])))
                e.item = (p["src"]["s"], p["src"]["p"])
                raise e
            busy |= {("w", p["dst"]["s"], tk), (sm, p["src"]["s"], sk)}
        return [j["id"] for j in new_jobs(user, op, plans)]


def _plan_transfer(user, body):
    op = body.get("op")
    if op not in ("copy", "move"):
        raise Refused("未知操作")
    items, dst = body.get("items") or [], body.get("dst") or {}
    if not isinstance(items, list) or not 0 < len(items) <= 200 or not all(isinstance(i, dict) for i in items) \
            or not isinstance(dst, dict):
        raise ValueError("bad request")
    s2, dst_dir = resolve_write(dst.get("s", ""), dst.get("p", ""))
    check_no_links(s2, dst_dir, want_dir=True)
    same = same_name_key(s2)
    plans, conflicts, names = [], [], set()
    busy = busy_targets()  # early, to name the item; plan_transfer checks again with the lock
    for it in items:
        try:
            if op == "move":
                s1, src = resolve_write(it.get("s", ""), it.get("p", ""), "源", allow_trash=True)
            else:
                s1, src = resolve(it.get("s", ""), it.get("p", ""))
            if src == "":
                raise Refused("不能复制或移动整个存储，请选择其中的文件或文件夹")
            name = posixpath.basename(src)
            if same(name) in names:  # "Report" and "report" are one folder on APFS and NTFS
                raise Refused(f"选中了两个同名的项目：{name}")
            names.add(same(name))
            k = kind_unlinked(s1, src)
            if k is None:  # missing: 403 all the same when the name is protected either way (no existence oracle)
                if blocked(src, False, home=is_home(s1), pool=is_pool(s1)) or blocked(src, True, home=is_home(s1), pool=is_pool(s1)):
                    raise Hidden("blocked path")
                raise FileNotFoundError
            if blocked(src, is_dir=k == "dir", home=is_home(s1), pool=is_pool(s1)):  # with its kind (a skill's state file): 403, audited
                raise Blocked("blocked path")
            check_no_links(s1, src, want_dir=k == "dir")
            target = (dst_dir + "/" + name).lstrip("/")
            if blocked(target, k == "dir", home=is_home(s2), pool=is_pool(s2)):
                raise Blocked("blocked path")
            back = op == "move" and s1["id"] == s2["id"] and trash_origin(s1, src) == target  # put back where it was
            if (put_back_blocked(target) or (write_blocked(target) and clash(s2, target)) if back  # rename only, no merge (Fable)
                    else write_blocked(target) or forms_write_blocked(s1, src, target)):
                raise WriteBlocked(write_msg(target))
            if exposes_blocked(s1, src, target):
                raise Refused(EXPOSE_MSG)
            tk, sk, sm = bkey(s2["id"], target), bkey(s1["id"], src), "w" if op == "move" else "r"
            if busy_at(busy, s2["id"], tk) or busy_at(busy, s1["id"], sk, sm):
                raise Refused(BUSY_MSG.format(name))
            refuse_name_only(src, k)
            if s1["id"] == s2["id"]:  # as the disk compares ("Proj" into "proj/sub" on APFS)
                if same(target) == same(src):
                    raise Refused("源和目标相同")
                if k == "dir" and (same(dst_dir) == same(src) or same(dst_dir).startswith(same(src) + "/")):
                    raise Refused("不能把文件夹放进它自己里面")
            existing = clash(s2, target)
            if existing and existing != k:
                raise Refused(f"目标已存在同名的{'文件' if existing == 'file' else '文件夹'}：{name}")
            if existing:
                conflicts.append(name)
            plans.append({"src": {"s": s1["id"], "p": src}, "dst": {"s": s2["id"], "p": dst_dir}, "dir": k == "dir"})
            busy |= {("w", s2["id"], tk), (sm, s1["id"], sk)}
        except Exception as e:  # the audit row names the item that was refused, not the first one
            e.item = (str(it.get("s", "")), str(it.get("p", "")))
            raise
    if conflicts and not body.get("overwrite"):
        raise Conflict(conflicts)
    for p in plans:
        p["overwrite"] = bool(body.get("overwrite"))
    return op, plans


def do_mkdir(s, rel):
    if s["type"] == "local":
        os.mkdir(os.path.join(s["root"], rel))
    else:
        rc("operations/mkdir", {"fs": fs_of(s, posixpath.dirname(rel)), "remote": posixpath.basename(rel)})
    forget(s["id"])


def make_dir(body):
    s, parent = resolve_write(body.get("s", ""), body.get("p", ""), is_dir=True)
    name = check_name(body.get("name"))
    s, rel = resolve_write(s["id"], (parent + "/" + name).lstrip("/"), is_dir=True)
    check_target(s, rel, True)
    check_no_links(s, parent, want_dir=True)
    if clash(s, rel):
        raise Conflict([name])
    with holding([(s, rel)]):  # inside a job's target: a cancel would remove it with the job's copy (Fable 2026-12-10)
        do_mkdir(s, rel)
    return s, rel


def rename(body):
    s, src = resolve_write(body.get("s", ""), body.get("p", ""), "源")
    if src == "":
        raise Refused("不能重命名存储根目录")
    name = check_name(body.get("name"))
    k = kind_unlinked(s, src)
    if k is None:
        raise FileNotFoundError
    check_no_links(s, src, want_dir=k == "dir")  # a hidden source is missing, before the new name is judged
    s, dst = resolve_write(s["id"], (posixpath.dirname(src) + "/" + name).lstrip("/"), is_dir=k == "dir")
    with holding([(s, src), (s, dst)]):  # both names: nothing may be renamed into a job's target either
        # every check while held, so no job or request of filehub's makes the target meanwhile (Fable 2026-12-10)
        if not (case_insensitive(s) and name.casefold() == posixpath.basename(src).casefold()):  # a case-only rename on APFS/NTFS keeps its name
            check_target(s, dst, k == "dir")
        if dst == src:
            return s, src, dst
        if clash(s, dst, allow=posixpath.basename(src)):  # a case-only rename of src itself is fine
            raise Conflict([name])
        if forms_write_blocked(s, src, dst):
            raise WriteBlocked(WRITE_BLOCKED_MSG)
        if k == "dir" and forms_write_blocked(s, src, src):  # the way back would be refused: one-way (code-review)
            raise WriteBlocked("这个文件夹里有开机自启动或会被自动执行的配置，改名后改不回来：请在主机上操作")
        if exposes_blocked(s, src, dst):
            raise Refused(EXPOSE_MSG)
        same_storage_rename(s, src, dst, k == "dir")
    forget(s["id"])
    return s, src, dst


TRASH_CHECKED = {}  # storage -> time the trash folder was last found real
TRASH_CHECK_S = 30


def trash_origin(s, rel):
    """Where an item in the trash was deleted from (.trash/<batch>/<rel> -> <rel>), or None. Putting it back there
    puts back only what was there (nothing writes into the trash), so a folder holding .config/tmux or
    .local/share/nvim may go back (code-review 2026-12-10: deleting ~/.local/share was one-way)."""
    parts = rel.split("/", 2)
    if len(parts) == 3 and in_trash(parts[0], s) and TRASH_BATCH.match(parts[1]):  # ".Trash" on ext4 is not it (Fable)
        return parts[2]
    return None


def check_trash_folder(s, batch):
    """The trash must be a real folder of the storage, or absent: a link named ".trash" (in any spelling the
    disk folds) would take the deleted item out of the storage (Fable 2026-12-10)."""
    if s["type"] != "local" and time.monotonic() - TRASH_CHECKED.get(s["id"], -1e9) < TRASH_CHECK_S:
        return  # SFTP: two stats a storage every TRASH_CHECK_S at most
    if s["type"] == "local":
        try:
            if not stat.S_ISDIR(os.lstat(os.path.join(s["root"], TRASH)).st_mode):
                raise Refused("回收站 .trash 不是文件夹：请在主机上处理")
        except FileNotFoundError:
            pass
    else:  # no link-following listing of the root: it would stat every link there (a hung NFS mount: code-review)
        real = real_entries(s, "", fresh=True)  # links skipped, none followed
        names = [n for n in real if n == TRASH or (case_insensitive(s) and disk_key(n) == TRASH)]
        if any(not real[n] for n in names):
            raise Refused("回收站 .trash 不是文件夹：请在主机上处理")
        # not in that listing: missing, or a link (skipped). A link to a folder lists; a missing name does not.
        if not names and listing_or_none(s, TRASH, dirs_only=False) is not None:
            raise Refused("回收站 .trash 是符号链接：请在主机上处理")
        TRASH_CHECKED[s["id"]] = time.monotonic()


def move_to_trash(s, rel, batch):
    """<root>/.trash/<batch>/<rel>; a rename on the same storage, nothing is copied."""
    check_trash_folder(s, batch)
    k = kind_of(s, rel)
    if blocked(rel, is_dir=None if k is None else k == "dir", home=is_home(s), pool=is_pool(s)):  # the real name (callers may have found it ignoring case)
        raise Blocked("blocked path")
    if k is None:
        raise FileNotFoundError
    check_no_links(s, rel, want_dir=k == "dir")
    target = f"{TRASH}/{batch}/{rel}"
    if s["type"] == "sftp":  # the parent folders inside the batch
        rc("operations/mkdir", {"fs": fs_of(s, TRASH), "remote": posixpath.dirname(f"{batch}/{rel}")})
    same_storage_rename(s, rel, target, k == "dir")
    forget(s["id"])
    return target


def purge_trash(now=None):
    """Delete trash batches older than TRASH_DAYS on every writable storage. Returns what was purged."""
    now = now or time.time()
    gone = []
    for s in [x for x in STORAGES.values() if writable(x)]:
        if s["type"] == "sftp" and PROBE.get(s["id"]) is False:
            continue
        try:
            if s["type"] == "local":
                base = os.path.join(s["root"], TRASH)
                try:
                    st = os.lstat(base)
                except FileNotFoundError:
                    continue
                if not stat.S_ISDIR(st.st_mode):  # a link (or a file) named .trash: never followed
                    continue
                names = [e.name for e in os.scandir(base) if e.is_dir(follow_symlinks=False)]
            else:
                if not any(n == TRASH or (case_insensitive(s) and disk_key(n) == TRASH) for n in real_entries(s, "", fresh=True)):
                    continue
                names = [n for n, d in real_entries(s, TRASH, fresh=True).items() if d]
        except Exception as e:  # noqa: BLE001 - one storage being down must not stop the others
            print(f"purge {s['id']}: {e}", flush=True)
            continue
        for n in names:
            m = TRASH_BATCH.match(n)
            if not m:
                continue  # not ours (someone's own .trash folder): never touched
            try:  # a batch-shaped name with an impossible date ("20261301-…") is not ours (code-review)
                t = datetime.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").replace(tzinfo=datetime.timezone.utc).timestamp()
            except ValueError:
                continue
            if now - t < TRASH_DAYS * 86400:
                continue
            try:
                with holding([(s, f"{TRASH}/{n}")]):  # not while a job restores from it (code-review 2026-12-10)
                    if s["type"] == "local":
                        shutil.rmtree(os.path.join(s["root"], TRASH, n))
                    else:
                        rc("operations/purge", {"fs": fs_of(s, TRASH), "remote": n}, timeout=600)
                audit("filehub", "purge", s["id"], f"{TRASH}/{n}", "ok")
                gone.append((s["id"], n))
            except Refused:
                continue  # busy: the next run
            except Exception as e:  # noqa: BLE001
                audit("filehub", "purge", s["id"], f"{TRASH}/{n}", "failed", detail=no_roots(str(e)))
        forget(s["id"])
    return gone


def flush_loop():
    """What a database error kept back is written within a minute of the database taking it again, not only
    when the next job starts (a restart before that would run a finished or cancelled job again: Fable)."""
    while True:
        time.sleep(60)
        try:
            if not DB_READY[0] and DB is not None:  # a start on a full or read-only volume (code-review 2026-12-10)
                setup_db()
            if DB_READY[0] and not JOBS_LOADED[0]:
                load_jobs()
            flush_unsaved()
        except Exception as e:  # noqa: BLE001
            print(f"flush: {e!r}", flush=True)


def purge_loop():
    time.sleep(300)
    while True:
        try:
            purge_trash()
        except Exception as e:  # noqa: BLE001
            print(f"purge: {e}", flush=True)
        time.sleep(6 * 3600)


def upload_check(s, rel, overwrite):
    """Before any byte is sent: may a file be uploaded to rel? Returns the existing twin's name, if any."""
    check_target(s, rel, False)
    k, twin = clash_entry(s, rel)
    if k == "dir":
        raise Refused("目标已存在同名的文件夹")
    if k == "file" and not overwrite:
        raise Conflict([twin])
    return twin


def file_version(s, rel):
    """The file's version, an opaque token: mtime and size (locally the mtime in nanoseconds; over SFTP
    whatever precision the server gives, usually seconds). FileNotFoundError when rel is not a file."""
    if s["type"] == "local":
        st = os.lstat(os.path.join(s["root"], rel))
        if not stat.S_ISREG(st.st_mode):
            raise FileNotFoundError(rel)
        return f"{st.st_mtime_ns}-{st.st_size}"
    item = rc("operations/stat", {"fs": fs_of(s, posixpath.dirname(rel)), "remote": posixpath.basename(rel)}).get("item")
    if not item or item.get("IsDir"):
        raise FileNotFoundError(rel)
    return f"{item.get('ModTime', '')}-{item.get('Size')}"


def check_unchanged(s, rel, twin, if_match):
    """The upload's precondition: the file it replaces (twin, the existing entry's own spelling) must still
    be at version if_match. Raises Stale otherwise, a missing file included. No precondition: None."""
    if if_match is None:
        return
    cur = None
    if twin:
        try:
            cur = file_version(s, (posixpath.dirname(rel) + "/" + twin).lstrip("/"))
        except FileNotFoundError:
            pass
    if cur != if_match:
        raise Stale(cur)


def upload(s, rel, size, stream, overwrite, user, if_match=None):
    """Write `size` bytes from `stream` to rel. The bytes go to a hidden temporary file next to it first;
    only once all of them arrived is an existing file (overwrite) moved to the trash and the new one
    renamed into place, so a broken upload never costs the old file. With if_match the existing file must
    be at that version, checked before any byte is taken and again just before it is replaced. Returns the
    new file's version (None if it cannot be read back)."""
    check_unchanged(s, rel, upload_check(s, rel, overwrite), if_match)
    parent = posixpath.dirname(rel)
    part = (parent + "/" + f".fh-upload-{secrets.token_hex(4)}.part").lstrip("/")

    def pump(write):
        left = size
        while left > 0:
            buf = stream.read(min(CHUNK, left))
            if not buf:
                raise IOError("上传中断")
            write(buf)
            left -= len(buf)

    try:
        if s["type"] == "local":
            with open(os.path.join(s["root"], part), "xb") as f:
                pump(f.write)
        else:
            # rclone rcat streams stdin to the remote (itself via a .partial name, renamed at the end).
            cmd = [RCLONE, "rcat", "--config", RCLONE_CONF, "--size", str(size), "--contimeout", "8s", "--timeout", "60s",
                   "--log-level", "ERROR", fs_of(s, part)]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                pump(proc.stdin.write)
                proc.stdin.close()
                err = proc.stderr.read().decode(errors="replace")
                if proc.wait(timeout=600) != 0:
                    raise IOError(err.strip()[-300:] or "上传失败")
            except BaseException:
                proc.kill()
                proc.wait()
                raise
            got = rc("operations/stat", {"fs": fs_of(s, parent), "remote": posixpath.basename(part)})
            if (got.get("item") or {}).get("Size") != size:
                raise IOError("上传后大小不一致")
        twin = upload_check(s, rel, overwrite)  # again: something may have appeared meanwhile
        check_unchanged(s, rel, twin, if_match)  # and may have been edited while the bytes arrived
        if twin:
            old = (parent + "/" + twin).lstrip("/")  # the existing file, in its own spelling
            moved = move_to_trash(s, old, trash_batch())
            audit(user, "trash", s["id"], old, "ok", s["id"], moved, "overwritten by upload")
        try:
            same_storage_rename(s, part, rel, False)
        except FileNotFoundError as e:  # a 404 here is not "missing": something was written; 502, audited
            raise IOError(f"上传的文件没能放到位置上：{str(e) or '目标文件夹不见了'}") from e
        part = None
        try:
            return file_version(s, rel)
        except (OSError, IOError):
            return None
    finally:
        if part:
            try:
                if s["type"] == "local":
                    os.unlink(os.path.join(s["root"], part))
                else:
                    rc("operations/deletefile", {"fs": fs_of(s, parent), "remote": posixpath.basename(part)})
            except (OSError, IOError):
                pass
        forget(s["id"])


class Counted:
    """A request body that counts what was read from it."""
    def __init__(self, f):
        self.f, self.n = f, 0

    def read(self, k):
        buf = self.f.read(k)
        self.n += len(buf)
        return buf


def drain(stream, size, cap=64 << 20):
    """Read and drop what is left of a refused upload body (up to cap; beyond that the connection is
    closed anyway). The page checks first (/upload-check), so this is the rare race."""
    left = min(size, cap)
    try:
        while left > 0:
            buf = stream.read(min(CHUNK, left))
            if not buf:
                return
            left -= len(buf)
    except OSError:
        pass


# ---------------------------------------------------------------- batch download (zip)
#
# The 文件 page's 下载 button for several entries (files and folders): POST /zip plans the archive (what
# the listing would show: no credential paths, no links, dotfiles only when the pane shows them), keeps
# the plan for ZIP_TTL under a random token bound to the user, and the browser then fetches GET /zip?t=
# as an ordinary download. The zip is written while it is sent, so nothing is staged and there is no
# size limit; folders count towards ZIP_MAX_FILES. Already-compressed files are stored, the rest
# deflated at level 1 (fast enough for the network). A file that is gone by download time is left out
# and named in "_缺少的文件.txt" inside the zip.

ZIP_TTL = 600
ZIP_MAX_FILES = 50_000
ZIPS = {}  # token -> plan
ZIPS_LOCK = threading.Lock()
ZIP_STORED = re.compile(r"(?i).*\.(jpe?g|png|gif|webp|heic|heif|avif|mp4|m4v|mov|mkv|webm|avi|ts|mp3|m4a|aac|flac|ogg|opus|"
                        r"zip|7z|rar|gz|tgz|bz2|xz|zst|dmg|iso|pdf|docx|xlsx|pptx|epub|jar|apk)$")
ZIP64_AT = 64 << 20  # zip64 from here on: a file this small cannot grow past 2 GiB during one download


def denied(e):
    """A storage refusing to read (file permissions), locally or reported by rclone over SFTP."""
    return isinstance(e, PermissionError) or (isinstance(e, OSError) and "permission denied" in str(e).lower())


GONE = {errno.ENOENT, errno.ENOTDIR, errno.ELOOP, getattr(errno, "EMLINK", -1)}  # EMLINK: BSD's O_NOFOLLOW


def open_at(name, flags, dir_fd, rel):
    """os.open relative to a folder. Missing, not a folder, or a link (O_NOFOLLOW) is FileNotFoundError;
    anything else (permission, EIO, a stale NFS handle) is raised as it is, never taken for missing."""
    try:
        return os.open(name, flags, dir_fd=dir_fd)
    except OSError as e:
        if e.errno in GONE:
            raise FileNotFoundError(rel) from e
        raise


def open_dir(s, rel, read=False):
    """A descriptor of local folder rel, opened one component at a time relative to the previous one with
    O_NOFOLLOW: a link anywhere on the way is refused, and nothing can be swapped in between a check
    and the use (unlike path-based calls). FileNotFoundError otherwise.

    The folders on the way are opened with O_PATH where there is one (Linux), which needs only search (x)
    permission, like a path-based open; the last one with O_RDONLY when read (to list it). With O_PATH,
    O_NOFOLLOW gives the link itself, which O_DIRECTORY then refuses (ENOTDIR)."""
    walk = getattr(os, "O_PATH", 0) or os.O_RDONLY
    d, nofollow = getattr(os, "O_DIRECTORY", 0), getattr(os, "O_NOFOLLOW", 0)
    parts = rel.split("/") if rel else []
    fd = os.open(s["root"], (os.O_RDONLY if read and not parts else walk) | d)
    try:
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            nfd = open_at(part, (os.O_RDONLY if read and last else walk) | d | nofollow, fd, rel)
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd


def open_regular(s, rel):
    """A local regular file, opened through open_dir and O_NOFOLLOW, and with O_NONBLOCK until fstat shows
    it is a regular file (opening a FIFO for reading would otherwise wait forever). FileNotFoundError when
    it is gone, reached through a link or not a regular file."""
    parent, name = posixpath.split(rel)
    if not name:
        raise FileNotFoundError(rel)
    fd = open_dir(s, parent)
    try:
        ffd = open_at(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | os.O_NONBLOCK, fd, rel)
    finally:
        os.close(fd)
    try:
        if not stat.S_ISREG(os.fstat(ffd).st_mode):
            raise FileNotFoundError(rel)
        os.set_blocking(ffd, True)
    except BaseException:
        os.close(ffd)
        raise
    return os.fdopen(ffd, "rb")


def zip_walk(s, rel, hidden, out, limit, unreadable):
    """Append (path below rel, is_dir, size, mtime) for everything under folder rel. A subfolder the
    storage will not list is left out and its path added to unreadable; one that is gone (or became a
    link) since its parent was listed is left out. Local folders are listed through open_dir."""
    stack = [""]
    while stack:
        sub = stack.pop()
        here = (rel + "/" + sub).strip("/")
        try:
            if s["type"] == "local":
                rows = []
                fd = open_dir(s, here, read=True)
                try:
                    with os.scandir(fd) as it:
                        for e in it:
                            if e.is_symlink():
                                continue
                            st = e.stat(follow_symlinks=False)
                            is_dir = stat.S_ISDIR(st.st_mode)
                            if not is_dir and not stat.S_ISREG(st.st_mode):
                                continue  # sockets, fifos, devices
                            rows.append((e.name, is_dir, 0 if is_dir else st.st_size, int(st.st_mtime)))
                finally:
                    os.close(fd)
            else:
                fs, path = remote(s, here)
                got = rc("operations/list", {"fs": fs, "remote": path, "opt": {"noMimeType": True}}, timeout=120)
                rows = [(e["Name"], bool(e.get("IsDir")), max(0, e.get("Size") or 0), parse_time(e.get("ModTime") or ""))
                        for e in got.get("list") or []]  # rclone (skip_links) lists no symlinks
        except OSError as e:
            if sub and isinstance(e, FileNotFoundError):  # gone, or a link now: leave out its folder entry too
                out[:] = [x for x in out if x[0] != sub]
                continue
            if not sub or not denied(e):
                raise
            unreadable.append(sub + "/")
            continue
        for name, is_dir, size, mtime in sorted(rows):
            child = (sub + "/" + name).lstrip("/")
            if blocked((rel + "/" + child).lstrip("/"), is_dir, home=is_home(s), pool=is_pool(s)) or (not hidden and name.startswith(".")):
                continue
            out.append((child, is_dir, size, mtime))
            if len(out) > limit:
                raise Refused(f"超过 {ZIP_MAX_FILES} 个文件，请分批下载")
            if is_dir:
                stack.append(child)


def zip_plan(user, body):
    """Check and expand a batch download; keep it for GET /zip."""
    s, rel = resolve(str(body.get("s", "")), str(body.get("p", "")))
    names = body.get("names")
    if not isinstance(names, list) or not 0 < len(names) <= 5000 or not all(isinstance(n, str) for n in names):
        raise ValueError("bad request")
    hidden = body.get("hidden") is True
    listed = {e["name"]: e for e in list_dir(s, rel, hidden)}  # checks rel; entries are real, unblocked names
    items = []  # (name in the zip, path in the storage, is_dir, size, mtime)
    unreadable = []  # names in the zip of folders the storage would not list
    for n in dict.fromkeys(names):
        e = listed.get(n)
        if e is None:
            raise FileNotFoundError(n)
        path = (rel + "/" + n).lstrip("/")
        if not e["dir"]:
            items.append((n, path, False, e["size"], e["mtime"]))
            continue
        items.append((n + "/", path, True, 0, e["mtime"]))
        below, bad = [], []
        zip_walk(s, path, hidden, below, ZIP_MAX_FILES - len(items), bad)
        items += [(n + "/" + c + ("/" if d else ""), path + "/" + c, d, size, mt) for c, d, size, mt in below]
        unreadable += [n + "/" + b for b in bad]
    files = [i for i in items if not i[2]]
    if len(names) == 1 and items[0][2]:
        name = names[0]
    else:
        name = f"{posixpath.basename(rel) or s.get('label') or s['id']}（{len(dict.fromkeys(names))} 项）"
    name = re.sub(r'[/\\:*?"<>|]+', "-", name).strip(" .") or "download"
    token = secrets.token_urlsafe(18)
    now = time.time()
    with ZIPS_LOCK:
        for t in [t for t, z in ZIPS.items() if now - z["at"] > ZIP_TTL]:
            del ZIPS[t]
        while len(ZIPS) >= 50:
            del ZIPS[min(ZIPS, key=lambda t: ZIPS[t]["at"])]
        ZIPS[token] = {"user": user, "sid": s["id"], "rel": rel, "items": items, "name": name + ".zip", "at": now,
                       "names": list(dict.fromkeys(names)), "unreadable": unreadable}
    return {"token": token, "name": name + ".zip", "files": len(files), "folders": len(items) - len(files),
            "bytes": sum(i[3] for i in files), "unreadable": len(unreadable)}


def zip_take(token, user):
    with ZIPS_LOCK:
        z = ZIPS.get(token)
        if z and (z["user"] != user or time.time() - z["at"] > ZIP_TTL):
            z = None
    return z if z and z["sid"] in STORAGES else None


def zip_time(t):
    try:
        d = datetime.datetime.fromtimestamp(t).timetuple()[:6]
    except (OverflowError, OSError, ValueError):
        d = (1980, 1, 1, 0, 0, 0)
    if d[0] < 1980:
        return (1980, 1, 1, 0, 0, 0)
    return d if d[0] <= 2107 else (2107, 12, 31, 23, 59, 58)  # a zip date cannot go past 2107


class ZipOut:
    """The response body for zipfile, sent chunked: write-only and not seekable, so zipfile streams (data
    descriptors). Only finish() sends the last chunk, so a download cut short by an error shows up in the
    browser as failed instead of as a complete, broken zip. After an error (dead) nothing more is sent."""

    def __init__(self, w):
        self.w, self.buf, self.dead, self.sent = w, bytearray(), False, time.monotonic()

    def write(self, b):
        if not self.dead:
            self.buf += b
            # Also every few seconds, so a slow stretch (many small files, fresh SFTP listings) keeps
            # bytes moving within the dashboard proxy's 300 s wait for /zip and Envoy's idle timeout.
            if len(self.buf) >= CHUNK or time.monotonic() - self.sent > 5:
                self.flush()
        return len(b)

    def flush(self):
        if self.buf and not self.dead:
            self.w.write(b"%x\r\n" % len(self.buf) + bytes(self.buf) + b"\r\n")
            self.buf.clear()
            self.sent = time.monotonic()

    def finish(self):
        self.flush()
        self.w.write(b"0\r\n\r\n")


def zip_source(s, rel, checked):
    """An open stream of a planned file, re-checked as it is read: still a regular file reached without
    links. Local: open_regular. SFTP: every folder on the way must list the next component as a real entry
    of the right kind. The listings are fresh and reused within a download (checked) for LISTING_TTL
    seconds after they finished, or three times as long as listing took when that is longer, so a slow
    host is not listed again for every file. FileNotFoundError when it is gone or no longer passes."""
    if s["type"] == "local":
        return open_regular(s, rel)
    parts = rel.split("/")
    for i, part in enumerate(parts):
        here = "/".join(parts[:i])
        hit = checked.get(here)  # (listed at, seconds it took, names)
        if not hit or time.monotonic() - hit[0] > max(LISTING_TTL, 3 * hit[1]):
            t0 = time.monotonic()
            names = real_entries(s, here, fresh=True)
            t1 = time.monotonic()
            hit = checked[here] = (t1, t1 - t0, names)
        if hit[2].get(part) is not (i < len(parts) - 1):
            raise FileNotFoundError(rel)
    fs, path = remote(s, rel)
    try:
        return urllib.request.urlopen(f"{RC}/[{urllib.parse.quote(fs, safe='')}]/{urllib.parse.quote(path)}", timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise FileNotFoundError(rel) from None
        if e.code == 403:
            raise PermissionError(rel) from None
        raise IOError(f"rclone {e.code}: {e.read(200).decode('utf-8', 'replace')}") from None  # denied() reads it


def write_zip(sink, s, items, unreadable=()):
    missing, denied_files, checked = [], list(unreadable), {}
    with zipfile.ZipFile(sink, "w", allowZip64=True) as zf:
        try:
            for arc, rel, is_dir, size, mtime in items:
                zi = zipfile.ZipInfo(arc, zip_time(mtime))
                if is_dir:
                    zi.external_attr = (0o40755 << 16) | 0x10
                    zf.writestr(zi, b"")
                    continue
                zi.external_attr = 0o644 << 16
                zi.compress_type = zipfile.ZIP_STORED if ZIP_STORED.match(arc) else zipfile.ZIP_DEFLATED
                zi.compress_level = 1
                zi.file_size = size  # zipfile picks zip64 from it
                try:
                    src = zip_source(s, rel, checked)
                except FileNotFoundError:
                    missing.append(arc)
                    continue
                except OSError as e:
                    if not denied(e):
                        raise
                    denied_files.append(arc)
                    continue
                with src, zf.open(zi, "w", force_zip64=size > ZIP64_AT) as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
            if missing or denied_files:
                note = ""
                if missing:
                    note += "打包时这些文件已经不在了（被删除、移走或改成了链接）：\n" + "\n".join(missing) + "\n\n"
                if denied_files:
                    note += "存储不让读取这些文件和文件夹（没有权限）：\n" + "\n".join(denied_files) + "\n"
                zf.writestr("_缺少的文件.txt", note)
        except BaseException:
            sink.dead = True  # before zipfile closes the entry and the archive: a broken zip must not look whole
            raise
    return missing + denied_files


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def user(self):
        return self.headers.get("X-Filehub-User", "?")

    def audit(self, action, sid, rel, result, *rest, **kw):
        if action == "read":  # previews (and every Range request of a video) go to the pod log only
            print(json.dumps({"at": int(time.time()), "user": self.user(), "action": action, "storage": sid, "path": rel,
                              "result": result}, ensure_ascii=False), flush=True)
            return
        audit(self.user(), action, sid, rel, result, *rest, **kw)

    def events(self):
        """Server-sent events: the job list whenever it changes, a comment every 15 s otherwise."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        seen = -1
        try:
            self.wfile.write(b"retry: 3000\n\n")
            while True:
                with JOBS_CHANGED:
                    if JOBS_VERSION[0] == seen:
                        JOBS_CHANGED.wait(timeout=15)
                    version = JOBS_VERSION[0]
                if version != seen:
                    seen = version
                    body = json.dumps({"jobs": jobs_view()}, ensure_ascii=False).encode()
                    self.wfile.write(b"event: jobs\ndata: " + body + b"\n\n")
                else:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                time.sleep(0.25)  # at most four updates a second
        except OSError:
            pass

    def refuse(self, e, action, sid, rel, *rest):
        """Map a policy or I/O error to a response, and log refusals."""
        if isinstance(e, Conflict):
            return self.send_json(409, {"ok": False, "error": "目标已存在", "conflicts": e.names})
        if isinstance(e, sqlite3.Error):  # nothing was started (new_jobs is one transaction)
            return self.send_json(503, {"ok": False, "error": "状态数据库写不进去（磁盘满或只读）：没有开始任何操作"})
        if isinstance(e, Stale):
            self.audit(action, sid, rel, "refused", *rest, detail="changed since read" if e.current else "gone since read")
            return self.send_json(409, {"ok": False, "stale": True, "version": e.current,
                                        "error": "文件在打开之后被改过" if e.current else "文件在打开之后被删除或移走了"})
        if isinstance(e, Blocked):  # Hidden too: audited the same, or 操作日志 would say which protected names exist
            self.audit(action, sid, rel, "blocked", *rest)
            return self.send_json(403, {"ok": False, "error": BLOCKED_MSG})
        if isinstance(e, PermissionError):  # the storage itself refused (file permissions)
            self.audit(action, sid, rel, "failed", *rest, detail=no_roots(str(e)))
            return self.send_json(403, {"ok": False, "error": "存储拒绝了这个操作（没有权限）"})
        if isinstance(e, Refused):
            self.audit(action, sid, rel, "refused", *rest, detail=str(e))
            return self.send_json(403, {"ok": False, "error": str(e)})
        if isinstance(e, (ValueError, AttributeError, TypeError, KeyError)):  # malformed request
            return self.send_json(400, {"ok": False, "error": str(e) if isinstance(e, ValueError) else "bad request"})
        if isinstance(e, FileNotFoundError):
            return self.send_json(404, {"ok": False, "error": "不存在"})
        if isinstance(e, FileExistsError):  # created meanwhile, between clash() and the write
            return self.send_json(409, {"ok": False, "error": "目标已存在",
                                        "conflicts": [posixpath.basename(str(e.filename or rel)).strip("/")]})
        if isinstance(e, (IOError, OSError)):
            msg = no_roots(str(e))  # storage-relative, as everything else filehub shows (Fable 2026-12-10)
            self.audit(action, sid, rel, "failed", *rest, detail=msg)
            return self.send_json(502, {"ok": False, "error": msg[:300] or "操作失败"})
        raise e

    def do_POST(self):
        self.headers_sent = False
        self.close_connection = True
        path = urllib.parse.urlsplit(self.path).path
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 < n <= 64_000 or "Transfer-Encoding" in self.headers:
            return self.send_json(400, {"ok": False, "error": "bad length"})
        try:
            body = json.loads(self.rfile.read(n))
            assert isinstance(body, dict)
            json.dumps(body, ensure_ascii=False).encode("utf-8")  # lone surrogates ("\\udc80") would crash the audit
        except Exception:
            return self.send_json(400, {"ok": False, "error": "bad json"})
        user = self.user()
        sid, rel = str(body.get("s", "")), str(body.get("p", ""))
        try:
            if path.startswith("/passkeys/"):  # the dashboard's admin-mode passkeys, not files
                return self.send_json(*passkey_store.handle(DB, DB_LOCK, path[len("/passkeys/"):], body))
            if path == "/mkdir":
                s, made = make_dir(body)
                index_refresh(s, made)
                self.audit("mkdir", s["id"], made, "ok")
                return self.send_json(200, {"ok": True, "path": made})
            if path == "/rename":
                s, src, dst = rename(body)
                index_forget(s, src)
                index_refresh(s, dst)
                self.audit("rename", s["id"], src, "ok", s["id"], dst)
                return self.send_json(200, {"ok": True, "path": dst})
            if path == "/trash":
                items = body.get("items") or []
                if not isinstance(items, list) or not 0 < len(items) <= 200:
                    raise Refused("请选择 1 到 200 项")
                checked, missing = [], []
                for it in items:  # check every item before moving any (a failure midway leaves the earlier ones in the trash)
                    sid, rel = str(it.get("s", "")), str(it.get("p", ""))
                    s, r = resolve_write(sid, rel, "要删除的项目")
                    if r == "":
                        raise Refused("不能删除存储根目录")
                    k = kind_unlinked(s, r)
                    rules = {"home": is_home(s), "pool": is_pool(s)}
                    if k is None:  # QA #5: a missing item used to fail after the earlier ones were trashed
                        if blocked(r, False, **rules) or blocked(r, True, **rules):  # no existence oracle
                            raise Hidden("blocked path")
                        missing.append(r)
                        continue
                    if blocked(r, is_dir=k == "dir", **rules):
                        raise Blocked("blocked path")
                    check_no_links(s, r, want_dir=k == "dir")
                    refuse_name_only(r, k)  # deleted, it could never be moved back (code-review 2026-12-10)
                    checked.append((s, r))
                if missing:  # nothing moved; say which ones
                    return self.send_json(404, {"ok": False, "missing": missing,
                                                "error": "不存在：" + "，".join(posixpath.basename(m) for m in missing[:5])
                                                + ("…" if len(missing) > 5 else "")})
                batch = trash_batch()
                done, failed = [], []
                with holding(checked):  # no job or rename may start on them meanwhile
                    for s, r in checked:
                        try:
                            moved = move_to_trash(s, r, batch)
                        except Exception as e:  # noqa: BLE001 - report each item; the earlier ones stay trashed
                            self.audit("trash", s["id"], r, "failed", detail=no_roots(str(e)))
                            failed.append({"s": s["id"], "p": r, "error": no_roots(str(e))[:200] or e.__class__.__name__})
                            continue
                        index_forget(s, r)
                        self.audit("trash", s["id"], r, "ok", s["id"], moved)
                        done.append(moved)
                if failed:
                    return self.send_json(207, {"ok": False, "error": f"{len(done)} 项已移到回收站，{len(failed)} 项失败",
                                                "trashed": done, "failed": failed})
                return self.send_json(200, {"ok": True, "trashed": done})
            if path == "/transfer":
                dst = body.get("dst") or {}
                first = (body.get("items") or [{}])[0] if isinstance(body.get("items"), list) else {}
                sid, rel = str(first.get("s", "")), str(first.get("p", ""))
                jobs = plan_transfer(user, body)
                return self.send_json(200, {"ok": True, "jobs": jobs})
            if path == "/upload-check":  # before the browser sends any bytes
                s, parent = resolve_write(sid, rel)
                check_no_links(s, parent, want_dir=True)
                names = body.get("names") or []
                if not isinstance(names, list) or not 0 < len(names) <= 500:
                    raise ValueError("bad request")
                conflicts = []
                for n in names:
                    s, target = resolve_write(s["id"], (parent + "/" + check_name(n)).lstrip("/"), is_dir=False)
                    try:
                        upload_check(s, target, False)
                    except Conflict as c:
                        conflicts += c.names
                return self.send_json(200, {"ok": True, "conflicts": conflicts})
            if path == "/zip":
                return self.send_json(200, {"ok": True, **zip_plan(user, body)})
            if path == "/cancel":
                jid = body.get("id")
                with JOBS_LOCK:  # one transition at a time with job_worker
                    job = JOBS.get(jid) if isinstance(jid, int) else None
                    state = job["state"] if job else None
                    if state in ("queued", "running"):
                        CANCEL.add(jid)
                    if state == "queued":
                        job.update(state="cancelled", finished=int(time.time()))
                if state not in ("queued", "running"):
                    return self.send_json(404, {"ok": False, "error": "没有这个进行中的任务"})
                if state == "running":  # written down, so a restart before the worker ends it does not run it on
                    job["spec"]["cancel"] = 1
                    try:
                        with DB_LOCK:
                            DB.execute("UPDATE jobs SET spec=? WHERE id=?", (json.dumps(job["spec"], ensure_ascii=False), jid))
                    except sqlite3.Error as e:
                        print(f"cancel {jid}: {e!r}", flush=True)
                if state == "queued":  # a running job is audited by its worker
                    save_final(job)  # a full disk keeps it for later; the cancel stands
                    sp = job["spec"]
                    self.audit(job["op"], sp["src"]["s"], sp["src"]["p"], "cancelled", sp["dst"]["s"], sp["dst"]["p"])
                return self.send_json(200, {"ok": True})
            return self.send_json(404, {"ok": False, "error": "not found"})
        except Exception as e:  # noqa: BLE001 - refuse() re-raises what it does not know
            extra = ()
            if path == "/transfer":
                d = body.get("dst") if isinstance(body.get("dst"), dict) else {}
                extra = (str(d.get("s", "")), str(d.get("p", "")))
            sid, rel = getattr(e, "item", (sid, rel))
            return self.refuse(e, path[1:], sid, rel, *extra)

    def do_PUT(self):
        self.headers_sent = False
        self.close_connection = True
        self.connection.settimeout(UPLOAD_IDLE)  # a stalled sender ends the upload (and its .part file)
        url = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        if url.path != "/upload":
            return self.send_json(404, {"ok": False, "error": "not found"})
        sid, rel = q.get("s", ""), (q.get("p", "") + "/" + q.get("name", "")).strip("/")
        try:
            size = int(self.headers.get("Content-Length") or "x")
        except ValueError:
            return self.send_json(411, {"ok": False, "error": "Content-Length required"})
        if size < 0 or "Transfer-Encoding" in self.headers:
            return self.send_json(400, {"ok": False, "error": "bad length"})
        body = Counted(self.rfile)
        try:
            s, parent = resolve_write(sid, q.get("p", ""))
            name = check_name(q.get("name"))
            s, rel = resolve_write(s["id"], (parent + "/" + name).lstrip("/"), is_dir=False)
            check_no_links(s, parent, want_dir=True)
            with holding([(s, rel)]):  # a copy planned while the bytes arrive must not replace them (code-review)
                version = upload(s, rel, size, body, q.get("overwrite") == "1", self.user(), q.get("if_match"))
            index_refresh(s, rel)
            self.audit("upload", s["id"], rel, "ok", detail=f"{size} bytes")
            return self.send_json(200, {"ok": True, "path": rel, "version": version})
        except Exception as e:  # noqa: BLE001
            drain(body, size - body.n)  # so the answer reaches the sender instead of a reset connection
            return self.refuse(e, "upload", sid, rel)

    def do_GET(self):
        self.headers_sent = False  # the handler object is reused across keep-alive requests
        url = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        if url.path == "/healthz":  # dead rclone = unhealthy, so the pod is restarted
            alive = RCLONE_PROC is None or RCLONE_PROC.poll() is None
            return self.send_json(200 if alive else 503, {"ok": alive})
        if url.path == "/storages":
            return self.send_json(200, {"ok": True, "storages": storages_view()})
        if url.path == "/jobs":
            return self.send_json(200, {"ok": True, "jobs": jobs_view()})
        if url.path == "/events":
            return self.events()
        if url.path == "/search":
            asked = [x for x in q.get("s", "").split(",") if x]
            sids = [x for x in asked if x in STORAGES]
            if asked and not sids:  # only unknown storages: nothing, not every storage
                return self.send_json(200, {"ok": True, "hits": []})
            sids = sids or None
            if IDX is None:
                return self.send_json(503, {"ok": False, "error": "搜索索引不可用（状态卷只读或已满）"})
            hits = [h for h in IDX.search(q.get("q", ""), sids, limit=400) if not index_blocked(h["path"], h.get("dir", False), STORAGES.get(h["storage"]))][:200]
            return self.send_json(200, {"ok": True, "hits": hits})  # filtered again: rows indexed under an older blocklist
        if url.path == "/space":
            try:
                s, rel = resolve(q.get("s", ""), q.get("p", ""))
            except Blocked:  # the same answer as /list for a credential path
                return self.send_json(403, {"ok": False, "error": BLOCKED_MSG})
            except PermissionError:
                return self.send_json(403, {"ok": False, "error": "存储拒绝了这个操作（没有权限）"})
            except ValueError as e:
                return self.send_json(400, {"ok": False, "error": str(e)})
            except (IOError, OSError) as e:
                return self.send_json(502, {"ok": False, "error": no_roots(str(e))[:300] or "读取失败"})
            if rel and blocked(rel, is_dir=True, home=is_home(s), pool=is_pool(s)):  # "kubeconfigs/": as /list (code-review)
                return self.send_json(404, {"ok": False, "error": "不存在"})
            if IDX is None:
                return self.send_json(503, {"ok": False, "error": "搜索索引不可用（状态卷只读或已满）"})
            sp = IDX.space(s["id"], rel)
            sp["items"] = [i for i in sp.get("items", []) if not index_blocked(i["path"], i.get("dir", False), s)]
            sp["largest"] = [i for i in sp.get("largest", []) if not index_blocked(i["path"], False, s)]
            return self.send_json(200, {"ok": True, "space": sp})
        if url.path == "/index":
            if IDX is None:
                return self.send_json(503, {"ok": False, "error": "搜索索引不可用（状态卷只读或已满）"})
            return self.send_json(200, {"ok": True, "runs": IDX.status(), "running": sorted(INDEXING)})
        if url.path == "/audit":
            before = q.get("before", "")
            return self.send_json(200, {"ok": True, "entries": audit_view(int(before) if before.isascii() and before.isdigit() else None)})
        if url.path == "/zip":
            z = zip_take(q.get("t", ""), self.user())
            if not z:
                return self.send_json(404, {"ok": False, "error": "下载链接已过期，请重新选择后再下载"})
            return self.send_zip(z)
        if url.path not in ("/list", "/file"):
            return self.send_json(404, {"ok": False, "error": "not found"})
        sid = q.get("s", "")
        try:
            s, rel = resolve(sid, q.get("p", ""))
        except Blocked:  # Hidden too (see refuse())
            self.audit(url.path[1:], sid, q.get("p", ""), "blocked")
            return self.send_json(403, {"ok": False, "error": BLOCKED_MSG})
        except PermissionError:
            return self.send_json(403, {"ok": False, "error": "存储拒绝了这个操作（没有权限）"})
        except (IOError, OSError) as e:  # SFTP down while checking the kind
            return self.send_json(502, {"ok": False, "error": no_roots(str(e))[:300] or "读取失败"})
        except ValueError as e:
            return self.send_json(400, {"ok": False, "error": str(e)})
        try:
            if url.path == "/list":
                return self.send_json(200, {"ok": True, "storage": sid, "path": rel, "entries": list_dir(s, rel, q.get("hidden") == "1")})
            if blocked(rel, is_dir=False, home=is_home(s), pool=is_pool(s)):  # resolve() could not apply the file rules (a skill's state)
                k = kind_unlinked(s, rel)
                if k == "dir" and not blocked(rel, is_dir=True, home=is_home(s), pool=is_pool(s)):
                    return self.send_json(400, {"ok": False, "error": "这是文件夹，不是文件"})
                self.audit("file", sid, rel, "blocked")  # there or not, file or hidden folder: the same row
                return self.send_json(403, {"ok": False, "error": BLOCKED_MSG})
            self.audit("download" if q.get("dl") == "1" else "read", sid, rel, "ok")
            return self.send_file(s, rel, q.get("dl") == "1")
        except Exception as e:
            if self.headers_sent:  # mid-body: a second response would corrupt the stream; just end it
                self.close_connection = True
                return
            if isinstance(e, FileNotFoundError):
                return self.send_json(404, {"ok": False, "error": "不存在"})
            if isinstance(e, PermissionError) and not isinstance(e, Blocked):
                return self.send_json(403, {"ok": False, "error": "存储拒绝了这个操作（没有权限）"})
            if isinstance(e, (IOError, OSError)):
                return self.send_json(502, {"ok": False, "error": str(e)[:300] or "读取失败"})
            print(f"filehub: {url.path} failed: {e!r}", file=sys.stderr, flush=True)
            return self.send_json(500, {"ok": False, "error": "文件服务出错"})

    headers_sent = False

    def end_headers(self):
        super().end_headers()
        self.headers_sent = True

    def send_zip(self, z):
        s = STORAGES[z["sid"]]
        nfiles = sum(1 for i in z["items"] if not i[2])
        picked = "、".join(z["names"])
        self.audit("download", s["id"], z["rel"], "ok",
                   detail=f"zip {z['name']}: {nfiles} 个文件；选中 {picked[:400]}{'…' if len(picked) > 400 else ''}")
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.disposition(z["name"], True)
        self.send_header("Transfer-Encoding", "chunked")  # the size is not known in advance (ZipOut)
        self.close_connection = True
        self.end_headers()
        sink = ZipOut(self.wfile)
        try:
            missing = write_zip(sink, s, z["items"], z["unreadable"])
            sink.finish()
        except Exception as e:  # noqa: BLE001 - mid-body: end without the last chunk; the browser marks it failed
            self.audit("download", s["id"], z["rel"], "failed", detail=f"zip {z['name']}: {str(e)[:200]}")
            return
        if missing:
            self.audit("download", s["id"], z["rel"], "ok", detail=f"zip {z['name']}: {len(missing)} 项没打包（已不在或没有权限）")

    def send_file(self, s, rel, download):
        name = posixpath.basename(rel) or "file"
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        check_no_links(s, rel, want_dir=False)
        # What the reader's save (an upload into the folder) would be refused for: then it offers no 编辑.
        self.no_write = "trash" if in_trash(rel, s) else "1" if write_blocked(rel) or write_blocked(posixpath.dirname(rel)) else ""
        try:
            if s["type"] == "local":
                f = open_regular(s, rel)  # no link on the way; a FIFO is refused instead of blocking this thread
                try:
                    return self.send_local(f, name, ctype, rng, download)
                finally:
                    f.close()
            return self.send_remote(s, rel, name, ctype, rng, download)
        finally:
            self.no_write = ""  # the handler serves the connection's next request too

    def send_local(self, f, name, ctype, rng, download):
        st = os.fstat(f.fileno())
        etag = f'"{st.st_mtime_ns}-{st.st_size}"'  # = file_version(), the token an upload's if_match takes
        size, start, end = st.st_size, 0, st.st_size - 1
        m = re.match(r"bytes=(\d*)-(\d*)$", rng or "")
        if m and size:
            if m.group(1):
                start, end = int(m.group(1)), min(size - 1, int(m.group(2)) if m.group(2) else size - 1)
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.send_header("ETag", etag)
                self.end_headers()
                return
        self.send_response(206 if m and size else 200)
        self.send_header("ETag", etag)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        if m and size:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.disposition(name, download)
        self.end_headers()
        f.seek(start)
        left = end - start + 1
        while left > 0:
            buf = f.read(min(CHUNK, left))
            if not buf:
                break
            self.wfile.write(buf)
            left -= len(buf)

    def send_remote(self, s, rel, name, ctype, rng, download):
        """SFTP: rclone's own HTTP serving of [remote:path] handles Range."""
        fs, path = remote(s, rel)
        m = re.match(r"bytes=(\d+)-", rng or "")
        etag = None
        if m or not rng:  # the version for the ETag (a whole read, or the first range), and QA #8 below
            item = rc("operations/stat", {"fs": fs_of(s, posixpath.dirname(rel)), "remote": posixpath.basename(rel)}).get("item") or {}
            size = item.get("Size")
            if item and not item.get("IsDir"):
                etag = f'"{item.get("ModTime", "")}-{size}"'  # = file_version()
        if m:  # QA #8: rclone answers a start past the end with the whole file; answer 416 like local does
            if size is not None and int(m.group(1)) >= size > 0:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        url = f"{RC}/[{urllib.parse.quote(fs, safe='')}]/{urllib.parse.quote(path)}"
        req = urllib.request.Request(url, headers={"Range": rng} if rng else {})
        try:
            up = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise FileNotFoundError from None
            raise IOError(f"rclone {e.code}") from None
        with up:
            self.send_response(up.status)
            if etag:
                self.send_header("ETag", etag)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            for h in ("Content-Length", "Content-Range"):
                if up.headers.get(h):
                    self.send_header(h, up.headers[h])
            self.disposition(name, download)
            self.end_headers()
            shutil.copyfileobj(up, self.wfile, CHUNK)

    def disposition(self, name, download):
        if getattr(self, "no_write", ""):
            self.send_header("X-Write-Blocked", self.no_write)
        kind = "attachment" if download else "inline"
        self.send_header("Content-Disposition", f"{kind}; filename*=UTF-8''{urllib.parse.quote(name)}")
        # Preview must never run content as this origin's script: sandbox it, no sniffing.
        self.send_header("X-Content-Type-Options", "nosniff")
        if mimetypes.guess_type(name)[0] != "application/pdf":  # a sandboxed PDF is refused by Chrome's viewer
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'")


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# ---------------------------------------------------------------- phase 4: search and space (filehub_index.py)

IDX = None
INDEX_HOUR_UTC = 9  # nightly rebuild at 04:00/05:00 New York, after the 02:20-03:40 backup jobs


def index_blocked(rel, is_dir=False, s=None):
    return blocked(rel, is_dir, pool=bool(s) and is_pool(s)) or in_trash(rel, s)


def index_rules(s):
    return lambda rel, is_dir=False: index_blocked(rel, is_dir, s)


def index_walk(s, sub=""):
    """Entries below <storage>/<sub>, paths relative to sub. NFS: os.walk; SFTP: rclone, one folder at a time."""
    # prune gets paths relative to sub; blocked() needs them relative to the storage root.
    prune = lambda rel: index_blocked(f"{sub}/{rel}" if sub else rel, True, s)  # prune is only asked about folders
    if s["type"] == "local":
        return FX.walk_local(os.path.join(s["root"], sub) if sub else s["root"], prune)
    return FX.walk_rclone(rc, fs_of(s, sub), parse_time, prune)


def index_refresh(s, rel):
    """Bring the index up to date for one path filehub just wrote (in the background; never fails a request)."""
    if IDX is None:
        return

    def run():
        try:
            k = kind_of(s, rel)
            if k == "file" and s["type"] == "local":
                st = os.lstat(os.path.join(s["root"], rel))
                k = ("file", (st.st_size, st.st_mtime))
            elif k == "file":  # SFTP: size and time from rclone
                item = rc("operations/stat", {"fs": fs_of(s, posixpath.dirname(rel)), "remote": posixpath.basename(rel)},
                          timeout=30).get("item") or {}
                k = ("file", (max(0, item.get("Size") or 0), parse_time(item.get("ModTime") or "")))
            IDX.refresh(s["id"], rel, k, index_walk(s, rel), index_rules(s))
        except Exception as e:  # noqa: BLE001
            print(f"index refresh {s['id']}:{rel}: {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()


def index_forget(s, rel):
    """Drop a path that was moved away or trashed (in the background, like index_refresh)."""
    if IDX is None:
        return

    def run():
        try:
            IDX.remove(s["id"], rel)
        except Exception as e:  # noqa: BLE001
            print(f"index remove {s['id']}:{rel}: {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()


INDEXING = set()


def index_storage(s):
    if s["id"] in INDEXING:
        return
    INDEXING.add(s["id"])
    try:
        t = time.time()
        ok = IDX.build(s["id"], index_walk(s), index_rules(s))
        print(json.dumps({"at": int(time.time()), "action": "index", "storage": s["id"], "ok": ok,
                          "seconds": round(time.time() - t, 1)}), flush=True)
        return ok
    finally:
        INDEXING.discard(s["id"])


def blocklist_fingerprint():
    """Changes whenever the credential rules change (BLOCKED_*, CRED_WORDS, CAMEL_WORDS, SAFE_EXT and the
    code of blocked() and name_blocked()), so the index
    is rebuilt and paths that became protected leave it, without anyone re-indexing by hand."""
    import inspect
    parts = [inspect.getsource(f) for f in (blocked, name_blocked, fold, hide_fold, dir_bases, in_skill_dir, copy_bases, skill_bases,
                                            agent_bases, readings, skill_ext_ok, index_blocked)]
    parts.append(repr(sorted(k for k, v in STORAGES.items() if is_pool(v))))  # a storage that became a pool
    for name in sorted(n for n in globals() if (n.startswith("BLOCKED") and n != "BLOCKED_MSG")
                       or n in ("CRED_WORDS", "CAMEL_WORDS", "KEY_FILES", "SAFE_EXT", "CONTROL", "SKILL_DIRS", "SKILL_EXEMPT", "SKILL_TAILS",
                                "AGENT_TAILS", "DIR_TAILS", "TRAILING", "INVISIBLE",
                                "SKILL_SH", "SKILL_DOC", "SKILL_NAMES")):
        v = globals()[name]
        parts.append(name + "=" + (v.pattern if hasattr(v, "pattern") else repr(sorted(v) if isinstance(v, (set, frozenset)) else v)))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def index_loop():
    """Storages never indexed get indexed a few minutes after start; all of them again every night, and
    all of them as soon as the blocklist has changed since the index was built."""
    time.sleep(int(os.environ.get("FILEHUB_INDEX_DELAY", "300")))
    done_day = None
    fp = blocklist_fingerprint()
    while True:
        known = {r["storage"]: r for r in IDX.status()}
        now = time.gmtime()
        nightly = now.tm_hour == INDEX_HOUR_UTC and done_day != now.tm_yday
        for s in list(STORAGES.values()):
            # per storage: a machine that was off when the rules changed is re-indexed when it is back (code-review)
            stale = IDX.meta("blocklist:" + s["id"]) != fp
            if stale or nightly or s["id"] not in known or known[s["id"]].get("entries") is None:
                if s["type"] == "sftp" and PROBE.get(s["id"]) is False:
                    continue  # the machine is off: keep its last index
                if index_storage(s) and stale:
                    IDX.meta("blocklist:" + s["id"], fp)
        if nightly:
            done_day = now.tm_yday
        time.sleep(600)


def main():
    global IDX
    threading.stack_size(16 << 20)  # the image's threads get 1 MiB: deeply nested JSON in a request must not overflow the C stack
    STORAGES.update(load_storages())
    open_db(STATE_DB)
    try:
        IDX = FX.Index(os.path.join(os.path.dirname(STATE_DB), "index.db"))
    except sqlite3.Error as e:  # read-only or full: files are served, search answers 503 (code-review 2026-12-10)
        print(f"search index: {e!r}", flush=True)
    global RCLONE_PROC
    RCLONE_PROC = start_rclone()  # copy/move/check run through rclone for local storages too
    if any(s["type"] == "sftp" for s in STORAGES.values()):
        threading.Thread(target=probe_loop, daemon=True).start()
    try:
        load_jobs()
    except sqlite3.Error as e:  # no job list then; the files are served all the same
        print(f"load jobs: {e!r}", flush=True)
    for _ in range(JOB_SLOTS):
        threading.Thread(target=job_worker, daemon=True).start()
    threading.Thread(target=purge_loop, daemon=True).start()
    threading.Thread(target=flush_loop, daemon=True).start()
    if IDX is not None:  # none on a read-only or full volume: no indexing until a restart (Fable 2026-12-10)
        threading.Thread(target=index_loop, daemon=True).start()
    print(f"filehub: {len(STORAGES)} storages on :{PORT}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    sys.exit(main())
