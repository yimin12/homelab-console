// 文件: one place for every storage (homelab develop.md 23.1). Left: the storages (TrueNAS datasets,
// app volumes, each machine's home and data directories). Right: two panes side by side (one on
// phones). Phase 3: drag between the panes to copy (hold Shift or ⌘ to move), new folder, rename,
// upload (buttons or drop files from the desktop), delete to the storage's .trash (purged after 30
// days). Copies and moves are jobs on the server; their progress streams in at the bottom
// (/api/files/events). Nothing is overwritten without asking. Phones: browse, preview, upload and
// download only. Data: /api/files/* (backend/filehub.py through the dashboard backend).
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AnimatePresence, motion } from "motion/react";
import { IconClose } from "../components/icons";
import { spring } from "../lib/motion";
import type { FileAudit, FileEntry, FileJob, FileRef, FileStorage } from "../lib/types";
import { bytes } from "../widgets/infra/kit";
import { FileSearch, SpacePanel } from "../widgets/files-find";
import { canRead, openReader, ReaderPanel } from "../widgets/reader/panel";
import { FILES_OPEN } from "../lib/router";

const api = (path: string, q: Record<string, string>) => `/api/files${path}?${new URLSearchParams(q)}`;
const fileUrl = (s: string, p: string, dl = false) => api("/file", { s, p, ...(dl ? { dl: "1" } : {}) });
const join = (a: string, b: string) => (a ? `${a}/${b}` : b);
const save = (href: string) => { const a = document.createElement("a"); a.href = href; a.download = ""; document.body.append(a); a.click(); a.remove(); };
const parent = (p: string) => p.split("/").slice(0, -1).join("/");
// .claude and .codex stay blocked in filehub except their skill folders (backend/filehub.py SKILL_DIRS, exact
// spelling): below one, the folders above it down to the storage root cannot be listed. How many leading
// components of path are such a blocked ancestor's (0: none).
const SKILL_ROOTS = [".claude/skills", ".codex/skills", ".claude/plugins/cache/*/*/*/skills", ".claude/plugins/synced/*/*/skills"].map((r) => r.split("/"));
function skillFloor(path: string): number {
  const parts = path ? path.split("/") : [];
  const root = SKILL_ROOTS.find((r) => parts.length >= r.length && r.every((q, i) => q === "*" || q === parts[i]));
  return root ? root.length : 0;
}
// Folders filehub refuses every write in (skill folders, .agents, claude-config, agent-skills: backend write_blocked): the
// pane offers no write actions there, as on a read-only storage.
// ... and their copies ("agent-skills.bak", ".agents (1)", "claude-config copy 2"): the agent folder with the backend's
// AGENT_MARK (folder-copy marks, no archive tails: "claude-config.zip" is a file), the skill folders below it with
// COPY_TAIL, and without trailing blanks (readings()). Not NFKC: the server decides, this only keeps the pane from
// offering what it would refuse.
const AGENT_MARK = String.raw`( copy( \d+| \(\d+\))?| - copy( \(\d+\))?| ?\(((another|\d+(st|nd|rd|th)) )?copy( \d+)?\)| ?\(\d+\)| \d+|` +
  String.raw`[._-](backup|bak\d*|old|orig|save|tmp|new|copy|\d+)|( - | ?)(副本|拷贝)( \d+| \(\d+\))?|的副本|` +
  String.raw`\.sync-conflict-\d{8}-\d{6}-[0-9a-z]{7}|\.~\d+~|#| ?\([^()/]*conflicted copy[^()/]*\)|~)`;
const COPY_MARK = String.raw`(${AGENT_MARK}|[._-](rej|dist|enc|b64|txt)|\.(gz|xz|bz2|zst|zip|tar|tgz|7z|rar|lz4|lzma|br|z|part|partial|crdownload))`;
// trailing blanks as the backend's TRAILING (Python's \s: NEL yes, BOM no; JS's \s differs)
const copyOf = (names: string, mark = COPY_MARK) =>
  String.raw`(copy of )?(${names})\d*${mark}{0,4}[\t\n\v\f\r\x1c-\x1f .\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*`;
const AGENT_DIR = new RegExp(`^${copyOf(String.raw`\.agents|claude-config|agent-skills`, AGENT_MARK)}$`, "iu"); // u: ſ and the Kelvin K fold as APFS does
// backend write_msg: the repo, 上下文, or (a copy, which neither changes) the host
const lockMsg = (path: string) => {
  const cs = path.split("/");
  return cs.some((c) => /^agent-skills$/iu.test(c)) ? "agent-skills 由仓库管理：在笔记本的 ~/agent-skills 里修改，commit 并 push（各节点 15 分钟内拉取）"
    : skillFloor(path) > 0 || cs.some((c) => /^(\.agents|claude-config)$/iu.test(c)) ? "skill 和 agent 配置在文件页只读：请到 AI 页的上下文分区，或在主机上修改"
    : "agent 和 skill 文件夹的副本名（如 agent-skills.bak、.agents (1)）在文件页只读：改名或挪走会让里面 skill 的状态文件显示出来，请在主机上处理";
};
const noWriteHere = (path: string) => skillFloor(path) > 0 || path.split("/").some((c) => AGENT_DIR.test(c));
// A skill folder at any depth (backend in_skill_dir(anywhere=True)).
const SKILL_ANY = new RegExp(String.raw`(^|\/)(\.claude\/skills|\.codex\/skills|\.claude\/plugins\/(cache\/[^/]+\/[^/]+\/[^/]+|synced\/[^/]+\/[^/]+)\/skills|` +
  `${copyOf(String.raw`\.agents|claude-config`, AGENT_MARK)}\/${copyOf("skills")}|${copyOf("agent-skills", AGENT_MARK)}\/${copyOf("skills|vendor")}|` +
  `${copyOf(String.raw`\.agents`, AGENT_MARK)}\/${copyOf("skills-archive")}|${copyOf("claude-config", AGENT_MARK)}\/${copyOf("archive")})(\/|$)`, "iu");
// What a move may take away: as noWriteHere, except that anything but a skill folder may leave the trash
// (backend resolve_write with allow_trash), and a drag offers no move the server refuses (code-review 2026-12-10).
const noMoveFrom = (path: string) =>
  path.split("/")[0].toLowerCase() === ".trash" // in any spelling: on a Mac it is ~/.Trash
    // its target would be write-blocked; an agent folder's copy may go back where it was (backend put_back_blocked)
    ? !path.includes("/") || SKILL_ANY.test(path) || /^(\.agents|claude-config|agent-skills)$/iu.test(base(path))
    : noWriteHere(path);
// One level up, skipping the blocked folders above a skill folder (straight to the storage root).
const upOf = (p: string) => (p.split("/").length <= skillFloor(p) ? "" : parent(p));
const base = (p: string) => p.split("/").pop() ?? p;
const date = (t: number) => (t ? new Date(t * 1000).toLocaleString("zh-CN", { year: "2-digit", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "");
const DRAG = "application/x-filehub";
// Drags carry this page's random token: a drag started on another site cannot pose as one of ours.
const DRAG_TOKEN = [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join(""); // works without https too
const MOVE_KEYS = (e: { shiftKey: boolean; metaKey: boolean }) => e.shiftKey || e.metaKey;

type Reply = { status: number; j: { ok?: boolean; error?: string; conflicts?: string[]; [k: string]: unknown } };
async function post(path: string, body: unknown): Promise<Reply> {
  try {
    const r = await fetch(`/api/files${path}`, { method: "POST", headers: { "X-Requested-With": "dashboard", "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return { status: r.status, j: await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` })) };
  } catch {
    return { status: 0, j: { ok: false, error: "网络错误" } };
  }
}

function useMedia(q: string) {
  const [m, setM] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [q]);
  return m;
}

const RESTARTING = "文件服务正在重启…会自动重试";
const backoff = (attempt: number) => Math.min(15000, 1500 * 2 ** attempt);

type PaneState = { storage: string | null; path: string; entries: FileEntry[] | null; error: string | null; hidden: boolean };
const empty: PaneState = { storage: null, path: "", entries: null, error: null, hidden: false };

function usePane(initial: string | null) {
  const [st, setSt] = useState<PaneState>({ ...empty, storage: initial });
  const [sel, setSel] = useState<Set<string>>(new Set());
  // Every load bumps the generation: a retry scheduled by an older load (another folder, or a chain that
  // was restarted by navigating) is dropped, so there is one retry chain at most, cleared on unmount.
  const gen = useRef(0);
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const load = useCallback((storage: string, path: string, hidden: boolean, keepSel = false, attempt = 0) => {
    const mine = ++gen.current;
    window.clearTimeout(timer.current);
    setSt((x) => ({ ...x, storage, path, hidden, entries: keepSel && x.storage === storage && x.path === path ? x.entries : null,
      error: attempt ? RESTARTING : null }));
    if (!keepSel) setSel(new Set());
    // While filehub restarts (every deploy, 30–60 s) the folder is asked for again with backoff, as long as
    // the pane still shows it; then the listing simply appears where the user was.
    const retry = () => {
      timer.current = window.setTimeout(() => { if (gen.current === mine) load(storage, path, hidden, true, attempt + 1); }, backoff(attempt));
    };
    fetch(api("/list", { s: storage, p: path, ...(hidden ? { hidden: "1" } : {}) }))
      .then((r) => { if (r.status === 502 || r.status === 503) throw new Error("restarting"); return r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` })); })
      .then((j) => {
        if (gen.current !== mine) return;
        setSt((x) => (x.storage === storage && x.path === path ? { ...x, entries: j.ok ? j.entries : null, error: j.ok ? null : j.error || "读取失败" } : x));
        if (j.ok) setSel((cur) => new Set([...cur].filter((n) => j.entries.some((e: FileEntry) => e.name === n))));
      })
      .catch(() => { if (gen.current !== mine) return; setSt((x) => (x.storage === storage && x.path === path ? { ...x, error: RESTARTING } : x)); retry(); });
  }, []);
  useEffect(() => { if (initial) load(initial, "", false); }, [initial, load]);
  const toggle = (name: string) => setSel((cur) => { const n = new Set(cur); if (n.has(name)) n.delete(name); else n.add(name); return n; });
  return {
    st, sel, toggle, clearSel: () => setSel(new Set()), selectAll: () => setSel(new Set((st.entries ?? []).map((e) => e.name))),
    open: (s: string, p = "") => load(s, p, st.hidden),
    reload: () => { if (st.storage) load(st.storage, st.path, st.hidden, true); },
    toggleHidden: () => st.storage && load(st.storage, st.path, !st.hidden),
  };
}
type Pane = ReturnType<typeof usePane>;

// ---------------------------------------------------------------- ask: confirm / name dialogs

type AskOpts = { title: string; body?: ReactNode; input?: string; confirm: string; danger?: boolean };
function useAsk(): [ReactNode, (o: AskOpts) => Promise<string | null>] {
  const [cur, setCur] = useState<(AskOpts & { done: (v: string | null) => void }) | null>(null);
  const [val, setVal] = useState("");
  const back = useRef<HTMLElement | null>(null); // focus goes back here when the dialog closes
  const ask = useCallback((o: AskOpts) => new Promise<string | null>((resolve) => {
    back.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setVal(o.input ?? "");
    setCur({ ...o, done: (v) => { setCur(null); resolve(v); } });
  }), []);
  const node = (
    <Dialog.Root open={Boolean(cur)} onOpenChange={(o) => !o && cur?.done(null)}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-[#05030c]/80" />
        <div className="safe-pad pointer-events-none fixed inset-0 z-50 flex items-center justify-center [--pad:1rem]">
          <Dialog.Content aria-describedby={undefined} onCloseAutoFocus={(e) => { if (back.current?.isConnected) { e.preventDefault(); back.current.focus(); } }}
            className="card pointer-events-auto flex w-full max-w-md flex-col gap-3 bg-[#140f2a] p-5">
            <Dialog.Title className="label">{cur?.title}</Dialog.Title>
            {cur?.body && <div className="text-[12.5px] text-muted">{cur.body}</div>}
            <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); if (cur && (cur.input === undefined || val.trim())) cur.done(cur.input === undefined ? "ok" : val.trim()); }}>
              {cur?.input !== undefined && (
                <input autoFocus value={val} onChange={(e) => setVal(e.target.value)} onFocus={(e) => { const i = e.target.value.lastIndexOf("."); e.target.setSelectionRange(0, i > 0 ? i : e.target.value.length); }}
                  className="rounded-md border border-white/10 bg-white/[0.04] px-3 py-2 text-[13px] text-ink outline-none focus:border-violet/60" />
              )}
              <div className="flex justify-end gap-2">
                <button type="button" className="btn" onClick={() => cur?.done(null)}>取消</button>
                <button type="submit" autoFocus={cur?.input === undefined} className={`btn ${cur?.danger ? "text-red" : "text-ink"}`}>{cur?.confirm}</button>
              </div>
            </form>
          </Dialog.Content>
        </div>
      </Dialog.Portal>
    </Dialog.Root>
  );
  return [node, ask];
}

function Crumbs({ label, path, onGo }: { label: string; path: string; onGo: (p: string) => void }) {
  const parts = path ? path.split("/") : [];
  const floor = skillFloor(path); // crumbs above a skill folder are blocked folders: shown, not links
  return (
    <div className="scroll-thin flex min-w-0 items-center gap-1 overflow-x-auto text-[12px] whitespace-nowrap">
      <button type="button" className="text-violet hover:underline" onClick={() => onGo("")}>{label}</button>
      {parts.map((p, i) => (
        <span key={i} className="flex items-center gap-1">
          <span className="text-faint">/</span>
          {i < floor - 1 ? <span className="text-faint" title="受保护的文件夹，只有其中的 skill 目录能打开">{p}</span>
            : <button type="button" className={i === parts.length - 1 ? "text-ink" : "text-muted hover:underline"} onClick={() => onGo(parts.slice(0, i + 1).join("/"))}>{p}</button>}
        </span>
      ))}
    </div>
  );
}

type Actions = {
  drop: (target: FileRef, e: React.DragEvent) => void;
  mkdir: (dir: FileRef) => void;
  upload: (dir: FileRef, files: File[]) => void;
  rename: (item: FileRef) => void;
  trash: (items: FileRef[]) => void;
  send: (op: "copy" | "move", items: FileRef[], from: number) => void;
  download: (dir: FileRef, names: string[], hidden: boolean, entries: FileEntry[]) => void;
};

function Pane({ pane, index, side, storages, active, other, otherPath, desktop, onFocus, onPreview, act }: {
  pane: Pane; index: number; side: string; storages: FileStorage[]; active: boolean; other: FileStorage | null; otherPath: string; desktop: boolean; onFocus: () => void;
  onPreview: (s: string, p: string) => void; act: Actions;
}) {
  const { st, open, toggleHidden, sel, toggle } = pane;
  const s = storages.find((x) => x.id === st.storage);
  const [over, setOver] = useState<string | null>(null); // "" = the pane itself, else a folder name
  const fileInput = useRef<HTMLInputElement>(null);
  const lockedHere = noWriteHere(st.path);
  const writable = Boolean(s && !s.readonly) && !lockedHere;
  // A drop target or a selected row inside a read-only folder (claude-config, .agents, a skill folder): the
  // server refuses those writes, so the pane does not offer them.
  const canWriteIn = (dir: string) => Boolean(s && !s.readonly) && !noWriteHere(dir);
  const picked = [...sel].map((n) => ({ s: st.storage!, p: join(st.path, n) }));
  const pickedWritable = writable && !picked.some((x) => noWriteHere(x.p));
  const pickedMovable = Boolean(s && !s.readonly) && !picked.some((x) => noMoveFrom(x.p));
  const otherWritable = Boolean(other && !other.readonly) && !noWriteHere(otherPath);
  const dragOver = (target: string) => (e: React.DragEvent) => {
    const t = e.dataTransfer.types;
    if (!canWriteIn(target ? join(st.path, target) : st.path) || !(t.includes(DRAG) || (t.includes("Files") && !t.includes(DRAG)))) {
      // A row that takes no drop is not the pane's folder either: without this the pane took it (code-review 2026-12-10)
      if (target) { e.stopPropagation(); setOver(null); }
      // ... and the browser must not take it: a file dropped there would open in place of the dashboard (code-review)
      if (t.includes("Files") || t.includes(DRAG)) { e.preventDefault(); e.dataTransfer.dropEffect = "none"; }
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    e.dataTransfer.dropEffect = t.includes(DRAG) && MOVE_KEYS(e) ? "move" : "copy";
    setOver(target);
  };
  const dropOn = (target: string) => (e: React.DragEvent) => {
    if (!canWriteIn(target ? join(st.path, target) : st.path) || !st.storage) {
      e.preventDefault(); // never the browser's own drop (it would leave the page)
      if (target) e.stopPropagation();
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    setOver(null);
    act.drop({ s: st.storage, p: target ? join(st.path, target) : st.path }, e);
  };
  return (
    <section onMouseDown={onFocus} onDragOver={dragOver("")} onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(null); }} onDrop={dropOn("")}
      className={`card flex min-h-[460px] min-w-0 flex-col gap-2 p-4 transition-shadow ${active ? "ring-1 ring-violet/50" : ""} ${over === "" ? "ring-2 ring-green/60" : ""}`}>
      {!s ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-1 text-[12px] text-faint">
          <span className="tag">{side}</span>
          <span>点左边的存储，会在这一栏打开</span>
        </div>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <span className={`tag shrink-0 ${active ? "text-ink" : "text-faint"}`} title="点左边的存储会打开到当前栏">{side}</span>
            <Crumbs label={s.label} path={st.path} onGo={(p) => open(s.id, p)} />
            <button type="button" onClick={toggleHidden} className={`btn ml-auto shrink-0 ${st.hidden ? "text-ink" : "text-faint"}`} title="显示以点开头的文件，包括回收站 .trash（凭据文件始终隐藏）">.隐藏</button>
          </div>
          <div className="flex min-h-[26px] flex-wrap items-center gap-1.5 text-[11.5px]">
            {!writable ? <span className="text-faint" title={lockedHere ? lockMsg(st.path) : undefined}>{lockedHere && s && !s.readonly ? "只读文件夹" : "只读存储"}</span> : (
              <>
                {desktop && <button type="button" className="btn" onClick={() => act.mkdir({ s: s.id, p: st.path })}>新建文件夹</button>}
                <button type="button" className="btn" onClick={() => fileInput.current?.click()}>上传</button>
                <input ref={fileInput} type="file" multiple hidden onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ""; if (f.length) act.upload({ s: s.id, p: st.path }, f); }} />
              </>
            )}
            {desktop && sel.size > 0 && (
              <>
                <span className="ml-1 text-faint">已选 {sel.size}</span>
                <button type="button" className="btn" onClick={() => act.download({ s: s.id, p: st.path }, [...sel], st.hidden, st.entries ?? [])}
                  title={sel.size > 1 || st.entries?.find((e) => sel.has(e.name))?.dir ? "打包成一个 zip 下载（包括文件夹里的内容，凭据文件除外）" : "下载这个文件"}>下载</button>
                {pickedWritable && sel.size === 1 && <button type="button" className="btn" onClick={() => act.rename(picked[0])}>重命名</button>}
                {pickedWritable && <button type="button" className="btn text-red" onClick={() => act.trash(picked)}>删除</button>}
                {other && otherWritable && (
                  <>
                    <button type="button" className="btn" onClick={() => act.send("copy", picked, index)} title={`复制到另一栏（${other.label}）`}>复制到另一栏</button>
                    {pickedMovable && <button type="button" className="btn" onClick={() => act.send("move", picked, index)} title={`移动到另一栏（${other.label}）`}>移动到另一栏</button>}
                  </>
                )}
                <button type="button" className="btn text-faint" onClick={pane.clearSel}>取消选择</button>
              </>
            )}
          </div>
          <div className={`grid ${desktop ? "grid-cols-[18px_minmax(0,1fr)_80px_120px]" : "grid-cols-[minmax(0,1fr)_80px] sm:grid-cols-[minmax(0,1fr)_80px_120px]"} gap-2 border-b border-white/[0.06] pb-1 text-[10.5px] text-faint`}>
            {desktop && <input type="checkbox" aria-label="全选" className="accent-violet" checked={Boolean(st.entries?.length) && sel.size === st.entries?.length}
              onChange={(e) => (e.target.checked ? pane.selectAll() : pane.clearSel())} />}
            <span>名称</span><span className="text-right">大小</span><span className="hidden text-right sm:block">修改时间</span>
          </div>
          <div className="scroll-thin -mx-1 flex max-h-[62vh] flex-col overflow-y-auto">
            {st.path && (
              <button type="button" className="rounded px-1 py-1 max-md:py-2 text-left text-[12.5px] text-muted hover:bg-white/[0.04]"
                onClick={() => open(s.id, upOf(st.path))}>↩ 上一级</button>
            )}
            {st.error ? <div className="p-3 text-[12px] text-red">{st.error}</div>
              : !st.entries ? Array.from({ length: 6 }, (_, i) => <div key={i} className="m-1 h-5 animate-pulse rounded bg-white/[0.04]" />)
              : st.entries.length === 0 ? <div className="p-3 text-[12px] text-faint">空文件夹{writable ? (desktop ? "（可以把文件拖到这里）" : "") : ""}</div>
              : st.entries.map((e) => (
                <div key={e.name} title={e.name} draggable={desktop}
                  onDragStart={(ev) => {
                    const items = sel.has(e.name) ? picked : [{ s: s.id, p: join(st.path, e.name) }];
                    ev.dataTransfer.setData(DRAG, JSON.stringify({ token: DRAG_TOKEN, items }));
                    ev.dataTransfer.effectAllowed = "copyMove";
                  }}
                  onDragOver={e.dir ? dragOver(e.name) : undefined} onDrop={e.dir ? dropOn(e.name) : undefined}
                  className={`grid ${desktop ? "grid-cols-[18px_minmax(0,1fr)_80px_120px]" : "grid-cols-[minmax(0,1fr)_80px] sm:grid-cols-[minmax(0,1fr)_80px_120px]"} items-center gap-2 rounded px-1 py-1 max-md:py-2 text-[12.5px] hover:bg-white/[0.04] ${sel.has(e.name) ? "bg-violet/10" : ""} ${over === e.name ? "ring-1 ring-green/70" : ""}`}>
                  {desktop && <input type="checkbox" aria-label={`选择 ${e.name}`} className="accent-violet" checked={sel.has(e.name)} onChange={() => toggle(e.name)} />}
                  <button type="button" className={`truncate text-left ${e.dir ? "text-ink" : "text-muted"}`}
                    onClick={() => (e.dir ? open(s.id, join(st.path, e.name)) : onPreview(s.id, join(st.path, e.name)))}>{e.dir ? "📁 " : ""}{e.name}</button>
                  <span className="num text-right text-[11px] text-faint">{e.dir ? "" : bytes(e.size, 1)}</span>
                  <span className="num hidden text-right text-[11px] text-faint sm:block">{date(e.mtime)}</span>
                </div>
              ))}
          </div>
        </>
      )}
    </section>
  );
}

// Files the reader panel cannot show (widgets/reader/kinds.ts): name and download only.
function Preview({ target, back, onClose }: { target: { s: string; p: string } | null; back: React.RefObject<HTMLElement | null>; onClose: () => void }) {
  const name = target?.p.split("/").pop() ?? "";
  return (
    <Dialog.Root open={Boolean(target)} onOpenChange={(o) => !o && onClose()}>
      <AnimatePresence>
        {target && (
          <Dialog.Portal forceMount>
            <Dialog.Overlay asChild forceMount>
              <motion.div className="fixed inset-0 z-40 bg-[#05030c]/85" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }} />
            </Dialog.Overlay>
            <div className="safe-pad pointer-events-none fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:[--pad:2rem]">
              <Dialog.Content asChild forceMount aria-describedby={undefined}
                onCloseAutoFocus={(e) => { if (back.current?.isConnected) { e.preventDefault(); back.current.focus(); } }}>
                <motion.div initial={{ opacity: 0, y: 24, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1, transition: spring.snappy }}
                  exit={{ opacity: 0, y: 12, transition: { duration: 0.14 } }}
                  className="card pointer-events-auto flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden bg-[#140f2a]">
                  <div className="flex items-center gap-3 px-5 pt-4 pb-2">
                    <Dialog.Title className="label min-w-0 truncate">{name}</Dialog.Title>
                    <a className="btn ml-auto shrink-0" href={fileUrl(target.s, target.p, true)} download>下载</a>
                    <Dialog.Close aria-label="关闭" className="rounded-md p-2 text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet"><IconClose size={18} /></Dialog.Close>
                  </div>
                  <div className="scroll-thin flex min-h-[240px] items-center justify-center overflow-auto px-5 pb-5">
                    <p className="text-[12px] text-faint">这种文件不能预览，可以下载。</p>
                  </div>
                </motion.div>
              </Dialog.Content>
            </div>
          </Dialog.Portal>
        )}
      </AnimatePresence>
    </Dialog.Root>
  );
}

const OPS: Record<string, string> = { copy: "复制", move: "移动", mkdir: "新建文件夹", rename: "重命名", trash: "删除", upload: "上传",
  download: "下载", purge: "清理回收站", list: "浏览", file: "读取" };
const PHASE: Record<string, string> = { count: "统计", copy: "传输", verify: "校验", cleanup: "删除源文件", rename: "改名" };
const STATE: Record<string, string> = { queued: "排队", running: "进行中", done: "完成", failed: "失败", cancelled: "已取消" };

type Upload = { id: number; name: string; loaded: number; total: number; state: "running" | "done" | "failed"; error?: string };

function putFile(dir: FileRef, f: File, overwrite: boolean, onProgress: (n: number) => void): Promise<Reply> {
  return new Promise((resolve) => {
    const x = new XMLHttpRequest();
    x.open("PUT", api("/upload", { s: dir.s, p: dir.p, name: f.name, ...(overwrite ? { overwrite: "1" } : {}) }));
    x.setRequestHeader("X-Requested-With", "dashboard");
    x.upload.onprogress = (e) => onProgress(e.loaded);
    x.onload = () => { let j: Reply["j"]; try { j = JSON.parse(x.responseText); } catch { j = { ok: false, error: `HTTP ${x.status}` }; } resolve({ status: x.status, j }); };
    x.onerror = () => resolve({ status: 0, j: { ok: false, error: "网络错误" } });
    x.send(f);
  });
}

// Space analysis of the folder open in the focused pane (phase 4, widgets/files-find.tsx).
function SpaceSheet({ target, onClose, onGo, label }: { target: { s: string; p: string } | null; onClose: () => void;
  onGo: (p: string) => void; label: (s: string) => string }) {
  return (
    <Dialog.Root open={Boolean(target)} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-[#05030c]/85" />
        <div className="safe-pad pointer-events-none fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:[--pad:2rem]">
          <Dialog.Content aria-describedby={undefined} className="card pointer-events-auto flex max-h-[88vh] w-full max-w-5xl flex-col overflow-hidden bg-[#140f2a]">
            <div className="flex items-center gap-3 px-5 pt-4 pb-2">
              <Dialog.Title className="label">空间分析</Dialog.Title>
              <span className="text-[11px] text-faint">按每晚的索引统计，filehub 自己的写入即时更新</span>
              <Dialog.Close aria-label="关闭" className="ml-auto rounded-md p-2 text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet"><IconClose size={18} /></Dialog.Close>
            </div>
            <div className="scroll-thin overflow-auto px-5 pb-5">
              {target && <SpacePanel storage={target.s} path={target.p} label={label(target.s)} onGo={onGo} />}
            </div>
          </Dialog.Content>
        </div>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function AuditLog({ open, onClose, label }: { open: boolean; onClose: () => void; label: (s: string) => string }) {
  const [rows, setRows] = useState<FileAudit[] | null>(null);
  const more = (before?: number) => fetch(api("/audit", before ? { before: String(before) } : {})).then((r) => r.json())
    .then((j) => setRows((cur) => (before ? [...(cur ?? []), ...(j.entries ?? [])] : j.entries ?? []))).catch(() => setRows([]));
  useEffect(() => { if (open) { setRows(null); more(); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps -- more() only sets state
  return (
    <Dialog.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-[#05030c]/85" />
        <div className="safe-pad pointer-events-none fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:[--pad:2rem]">
          <Dialog.Content aria-describedby={undefined} className="card pointer-events-auto flex max-h-[88vh] w-full max-w-5xl flex-col overflow-hidden bg-[#140f2a]">
            <div className="flex items-center gap-3 px-5 pt-4 pb-2">
              <Dialog.Title className="label">操作日志</Dialog.Title>
              <span className="text-[11px] text-faint">每次写入、下载和被拒绝的请求</span>
              <Dialog.Close aria-label="关闭" className="ml-auto rounded-md p-2 text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet"><IconClose size={18} /></Dialog.Close>
            </div>
            <div className="scroll-thin overflow-auto px-5 pb-5">
              {!rows ? <div className="h-24 animate-pulse rounded bg-white/[0.03]" /> : rows.length === 0 ? <p className="text-[12px] text-faint">还没有记录</p> : (
                <table className="w-full text-left text-[11.5px]">
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.id} className="border-b border-white/[0.04] align-top">
                        <td className="num py-1 pr-3 whitespace-nowrap text-faint">{date(r.at)}</td>
                        <td className="py-1 pr-3 text-muted">{r.user}</td>
                        <td className="py-1 pr-3 whitespace-nowrap text-ink">{OPS[r.action] ?? r.action}</td>
                        <td className="py-1 pr-3 break-all text-muted">{label(r.storage)}:/{r.path}{r.dst_storage ? <span className="text-faint"> → {label(r.dst_storage)}:/{r.dst_path}</span> : null}</td>
                        <td className={`py-1 whitespace-nowrap ${r.result === "ok" ? "text-green" : "text-red"}`} title={r.detail ?? ""}>{r.result}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {rows && rows.length > 0 && rows.length % 200 === 0 && <button type="button" className="btn mt-3" onClick={() => more(rows[rows.length - 1].id)}>更早的</button>}
            </div>
          </Dialog.Content>
        </div>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

// A link into this page: /files?s=<storage>&p=<folder>&f=<file> opens the folder in the left pane (the AI
// page's 上下文 list links skills here), once the storage list has loaded: an unknown or offline storage
// gets a notice instead. The file opens in the reader only when this app made the link (FILES_OPEN, set just
// before navigating), so a link from outside cannot make the browser fetch and render a file without a
// click. Read once; the query is then dropped from the address.
type DeepLink = { s: string; p: string; f: string | null; open: boolean };
function readDeepLink(): DeepLink | null {
  const q = new URLSearchParams(location.search);
  const s = q.get("s");
  if (!s) return null;
  let open = false;
  try { open = sessionStorage.getItem(FILES_OPEN) === location.pathname + location.search; } catch { /* storage off */ }
  return { s, p: q.get("p") ?? "", f: q.get("f"), open };
}

export default function Files() {
  const [deep] = useState(readDeepLink);
  const [storages, setStorages] = useState<FileStorage[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const [preview, setPreview] = useState<{ s: string; p: string } | null>(null);
  const previewBack = useRef<HTMLElement | null>(null); // the row that opened the preview gets focus back
  const [jobs, setJobs] = useState<FileJob[]>([]);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [showLog, setShowLog] = useState(false);
  const [space, setSpace] = useState<{ s: string; p: string } | null>(null);
  const [askNode, ask] = useAsk();
  const wide = useMedia("(min-width: 1280px)");
  const desktop = useMedia("(min-width: 1024px) and (pointer: fine)");
  useEffect(() => {
    let alive = true, attempt = 0, timer = 0;
    const load = () => fetch("/api/files/storages")
      .then((r) => { if (r.status === 502 || r.status === 503) throw new Error("restarting"); return r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` })); })
      .then((j) => {
        if (!alive) return;
        if (j.ok) {
          setStorages(j.storages);
          setErr(null);
          if (attempt) reloadRef.current(); // back after a restart: refresh the open folders
          attempt = 0;
        } else setErr(j.error || "读取失败");
        timer = window.setTimeout(load, 60000); // keep polling either way
      })
      .catch(() => {
        if (!alive) return;
        setErr(RESTARTING); // filehub restarts on every deploy: retry with backoff instead of giving up
        timer = window.setTimeout(load, backoff(attempt++));
      });
    load();
    return () => { alive = false; window.clearTimeout(timer); };
  }, []);
  const panes = [usePane(deep ? null : "nas-media"), usePane(null)];
  useEffect(() => {
    if (!deep) return;
    history.replaceState(history.state, "", location.pathname + location.hash);
    try { sessionStorage.removeItem(FILES_OPEN); } catch { /* storage off */ }
  }, [deep]);
  const reloadRef = useRef(() => {});
  reloadRef.current = () => panes.forEach((p) => p.reload());
  const say = (m: string) => { setNotice(m); window.setTimeout(() => setNotice((c) => (c === m ? null : c)), 8000); };
  const deepDone = useRef(false);
  const openLeft = panes[0].open;
  useEffect(() => {
    if (!deep || !storages || deepDone.current) return;
    deepDone.current = true;
    const s = storages.find((x) => x.id === deep.s);
    if (!s || s.online === false) {
      openLeft("nas-media");
      say(s ? `${s.label} 现在离线，链接里的文件夹打不开` : "链接里的存储不存在");
      return;
    }
    openLeft(deep.s, deep.p);
    if (!deep.f || !deep.open) return;
    const path = join(deep.p, deep.f);
    if (canRead(deep.s, path)) openReader(deep.s, path);
    else setPreview({ s: deep.s, p: path });
  }, [deep, storages, openLeft]); // eslint-disable-line react-hooks/exhaustive-deps -- say: setters only

  // Job progress: server-sent events; a job that just ended refreshes the panes.
  useEffect(() => {
    const seen = new Map<number, string>();
    const es = new EventSource("/api/files/events");
    es.addEventListener("jobs", (e) => {
      const list: FileJob[] = JSON.parse((e as MessageEvent).data).jobs ?? [];
      let ended = false;
      for (const j of list) {
        const was = seen.get(j.id);
        if (was && was !== j.state && ["done", "failed", "cancelled"].includes(j.state)) ended = true;
        seen.set(j.id, j.state);
      }
      setJobs(list);
      if (ended) reloadRef.current();
    });
    return () => es.close();
  }, []);

  const label = useCallback((id: string) => storages?.find((s) => s.id === id)?.label ?? id, [storages]);
  const groups = useMemo(() => {
    const m = new Map<string, FileStorage[]>();
    for (const s of storages ?? []) m.set(s.group, [...(m.get(s.group) ?? []), s]);
    return [...m.entries()];
  }, [storages]);

  const transfer = async (op: "copy" | "move", items: FileRef[], dst: FileRef) => {
    let r = await post("/transfer", { op, items, dst });
    if (r.status === 409 && r.j.conflicts) {
      const ok = await ask({
        title: "目标里已有同名项目，覆盖吗？", confirm: "覆盖", danger: true,
        body: <div className="flex flex-col gap-1"><span>被覆盖的旧文件会放进目标存储的回收站（30 天后清除）。</span>
          <ul className="scroll-thin max-h-40 overflow-auto text-ink">{r.j.conflicts.map((n) => <li key={n} className="truncate">• {n}</li>)}</ul></div>,
      });
      if (!ok) return;
      r = await post("/transfer", { op, items, dst, overwrite: true });
    }
    if (!r.j.ok) say(r.j.error || "操作失败");
  };
  const uploadSeq = useRef(1);
  const upload = async (dir: FileRef, files: File[]) => {
    const run = async (f: File, overwrite: boolean) => {
      const id = uploadSeq.current++;
      setUploads((u) => [{ id, name: f.name, loaded: 0, total: f.size, state: "running" as const }, ...u].slice(0, 20));
      const r = await putFile(dir, f, overwrite, (n) => setUploads((u) => u.map((x) => (x.id === id ? { ...x, loaded: n } : x))));
      setUploads((u) => (r.status === 409 ? u.filter((x) => x.id !== id)
        : u.map((x) => (x.id === id ? { ...x, loaded: r.j.ok ? x.total : x.loaded, state: r.j.ok ? "done" : "failed", error: r.j.error } : x))));
      return r;
    };
    // Ask filehub first, so a refusal or a name clash never waits for (or breaks) a large body.
    const pre = await post("/upload-check", { ...dir, names: files.map((f) => f.name) });
    if (!pre.j.ok) { say(pre.j.error || "不能上传到这里"); return; }
    const taken = new Set((pre.j.conflicts ?? []).map((n) => n.toLowerCase()));
    const conflicts: File[] = files.filter((f) => taken.has(f.name.toLowerCase()));
    for (const f of files.filter((f) => !taken.has(f.name.toLowerCase()))) {
      const r = await run(f, false);
      if (r.status === 409) conflicts.push(f);
    }
    if (conflicts.length) {
      const ok = await ask({ title: `${conflicts.length} 个文件已存在，覆盖吗？`, confirm: "覆盖", danger: true,
        body: <div className="flex flex-col gap-1"><span>旧文件会放进回收站（30 天后清除）。</span>
          <ul className="scroll-thin max-h-40 overflow-auto text-ink">{conflicts.map((f) => <li key={f.name} className="truncate">• {f.name}</li>)}</ul></div> });
      if (ok) for (const f of conflicts) await run(f, true);
    }
    reloadRef.current();
  };
  const act: Actions = {
    drop: (target, e) => {
      const raw = e.dataTransfer.getData(DRAG);
      if (raw) {
        let items: FileRef[];
        try {
          const d = JSON.parse(raw);
          if (d?.token !== DRAG_TOKEN || !Array.isArray(d.items)) return;
          items = d.items;
        } catch { return; }
        const op = MOVE_KEYS(e) ? "move" : "copy";
        if (items.some((i) => i.s === target.s && (parent(i.p) === target.p || i.p === target.p))) return; // dropped where it already is
        if (op === "move" && items.some((i) => noMoveFrom(i.p))) {
          say("这里是只读文件夹，只能复制：拖放时不要按 Shift 或 ⌘");
          return;
        }
        void transfer(op, items, target);
      } else if (e.dataTransfer.files.length) {
        void upload(target, [...e.dataTransfer.files]);
      }
    },
    mkdir: async (dir) => {
      const name = await ask({ title: "新建文件夹", input: "新建文件夹", confirm: "创建" });
      if (!name) return;
      const r = await post("/mkdir", { ...dir, name });
      if (!r.j.ok) say(r.status === 409 ? `已存在：${name}` : r.j.error || "失败");
      reloadRef.current();
    },
    upload: (dir, files) => void upload(dir, files),
    rename: async (item) => {
      const name = await ask({ title: "重命名", input: base(item.p), confirm: "改名" });
      if (!name || name === base(item.p)) return;
      const r = await post("/rename", { ...item, name });
      if (!r.j.ok) say(r.status === 409 ? `已存在：${name}` : r.j.error || "失败");
      reloadRef.current();
    },
    trash: async (items) => {
      const ok = await ask({ title: `删除 ${items.length} 项？`, confirm: "移到回收站", danger: true,
        body: <div className="flex flex-col gap-1"><span>会移到这个存储的 .trash（打开“.隐藏”能看到），30 天后自动清除。</span>
          <ul className="scroll-thin max-h-40 overflow-auto text-ink">{items.map((i) => <li key={i.p} className="truncate">• {base(i.p)}</li>)}</ul></div> });
      if (!ok) return;
      const r = await post("/trash", { items });
      const failed = (r.j.failed as { p: string; error: string }[] | undefined) ?? [];
      if (!r.j.ok) say((r.j.error || "删除失败") + (failed.length ? `：${failed.map((f) => `${base(f.p)}（${f.error}）`).join("，")}` : ""));
      reloadRef.current();
    },
    send: (op, items, from) => {
      const other = panes[1 - from];
      if (other.st.storage) void transfer(op, items, { s: other.st.storage, p: other.st.path });
    },
    // One file: its own download. Several, or a folder: filehub plans a zip (POST /zip), then the browser
    // downloads it like any file; it is built while it downloads, so the browser shows no total size.
    download: async (dir, names, hidden, entries) => {
      const one = names.length === 1 ? entries.find((e) => e.name === names[0]) : undefined;
      if (one && !one.dir) { save(fileUrl(dir.s, join(dir.p, one.name), true)); return; }
      say(`正在准备 ${names.length} 项…`);
      const r = await post("/zip", { ...dir, names, hidden });
      if (!r.j.ok) { say(r.j.error || "打包失败"); return; }
      save(api("/zip", { t: String(r.j.token) }));
      const locked = Number(r.j.unreadable) || 0;
      say(`开始下载 ${String(r.j.name)}：${Number(r.j.files)} 个文件，共 ${bytes(Number(r.j.bytes))}。边打包边下载，浏览器里不显示总大小。` +
        (locked ? `有 ${locked} 个文件夹没有读取权限，没打包，名字写在 zip 里的 _缺少的文件.txt。` : ""));
    },
  };

  // Where a click in the storage list opens: the focused pane, unless the other one is still empty.
  const pick = (id: string) => {
    let t = wide ? active : 0;
    if (wide && panes[t].st.storage && !panes[1 - t].st.storage) t = 1 - t;
    setActive(t);
    panes[t].open(id);
  };
  const running = jobs.filter((j) => j.state === "running" || j.state === "queued").length + uploads.filter((u) => u.state === "running").length;
  const shown = [...jobs.slice(0, 8)];
  if (err && !storages) return <div className="card mt-2 flex min-h-[140px] items-center justify-center p-5" role="status"><span className="num text-[12px] text-faint">$ {err}</span></div>;
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[220px_minmax(0,1fr)]">
      <aside className="card flex min-w-0 flex-col gap-3 p-4">
        <div className="flex items-center gap-2">
          <span className="chip self-start">storage // {storages?.length ?? "…"}</span>
          {wide && <span className="ml-auto text-[10.5px] text-faint">打开到{active === 0 ? "左栏" : "右栏"}</span>}
        </div>
        <div className="flex max-h-[30vh] flex-col gap-3 overflow-y-auto lg:max-h-none">
          {!storages ? <div className="h-40 animate-pulse rounded bg-white/[0.03]" /> : groups.map(([g, list]) => (
            <div key={g} className="flex flex-col gap-0.5">
              <div className="text-[10.5px] tracking-wide text-faint uppercase">{g}</div>
              {list.map((s) => (
                <button key={s.id} type="button" onClick={() => pick(s.id)} disabled={s.online === false}
                  className={`flex items-center gap-2 rounded px-2 py-1 max-md:py-2.5 text-left text-[12.5px] hover:bg-white/[0.05] disabled:cursor-not-allowed disabled:opacity-40 ${panes.some((p) => p.st.storage === s.id) ? "bg-white/[0.06] text-ink" : "text-muted"}`}>
                  <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${s.online === false ? "bg-faint" : s.online ? "bg-green" : "bg-amber"}`} />
                  <span className="min-w-0 truncate">{s.label}</span>
                  {s.readonly && <span className="num ml-auto shrink-0 text-[9.5px] text-faint">只读</span>}
                  {s.total ? <span className={`num shrink-0 text-[10px] text-faint ${s.readonly ? "" : "ml-auto"}`}>{bytes(s.free ?? 0, 0)}</span> : null}
                </button>
              ))}
            </div>
          ))}
        </div>
      </aside>
      <div className="flex min-w-0 flex-col gap-3">
        <FileSearch labels={Object.fromEntries((storages ?? []).map((s) => [s.id, s.label]))}
          onOpen={(s, folder) => panes[wide ? active : 0].open(s, folder)} />
        <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
          {panes.map((p, i) => (
            <div key={i} className={i === 1 ? "hidden xl:block" : ""}>
              <Pane pane={p} index={i} side={i === 0 ? "左栏" : "右栏"} storages={storages ?? []} active={wide && active === i} desktop={desktop}
                other={wide ? storages?.find((s) => s.id === panes[1 - i].st.storage) ?? null : null} otherPath={panes[1 - i].st.path}
                onFocus={() => setActive(i)} onPreview={(s, path) => {
                  if (canRead(s, path)) return openReader(s, path); // every viewer is the reader panel
                  previewBack.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
                  setPreview({ s, p: path });
                }} act={act} />
            </div>
          ))}
        </div>
        <div className="card flex flex-col gap-2 px-4 py-2.5 text-[11.5px]">
          <div className="flex flex-wrap items-center gap-3 text-faint">
            <span className="chip">jobs // {running}</span>
            <span className="min-w-0 flex-1">{desktop && wide ? "在两栏之间拖动 = 复制，按住 Shift 或 ⌘ 拖动 = 移动；从桌面拖文件进来 = 上传。覆盖前会先问。凭据文件（.ssh、.env、密钥等）始终隐藏，也不会被复制。" : "可以浏览、预览、下载和上传。复制、移动、改名和删除请用电脑。"}</span>
            {panes[wide ? active : 0].st.storage && (
              <button type="button" className="btn" onClick={() => { const p = panes[wide ? active : 0].st; setSpace({ s: p.storage!, p: p.path }); }}>空间分析</button>
            )}
            <button type="button" className="btn" onClick={() => setShowLog(true)}>操作日志</button>
          </div>
          {notice && <div className="text-red">{notice}</div>}
          {[...uploads.slice(0, 5).map((u) => (
            <div key={`u${u.id}`} className="grid grid-cols-[minmax(0,1fr)_minmax(80px,200px)_70px] items-center gap-3">
              <span className="truncate text-muted">上传 {u.name}{u.error ? <span className="text-red"> · {u.error}</span> : null}</span>
              <div className="h-1.5 overflow-hidden rounded bg-white/[0.06]"><div className={`h-full origin-left ${u.state === "failed" ? "bg-red" : "bg-violet"}`} style={{ transform: `scaleX(${u.total ? u.loaded / u.total : 1})` }} /></div>
              <span className="num text-right text-faint">{u.state === "running" ? `${Math.round(u.total ? (100 * u.loaded) / u.total : 0)}%` : u.state === "done" ? "完成" : "失败"}</span>
            </div>
          )), ...shown.map((j) => {
            const pct = j.state === "done" ? 100 : j.state === "cancelled" ? 0 : j.total ? Math.min(100, (100 * j.bytes) / j.total) : 0;
            return (
              <div key={j.id} className="grid grid-cols-[minmax(0,1fr)_minmax(80px,200px)_70px] items-center gap-3">
                <span className="truncate text-muted" title={`${label(j.spec.src.s)}:/${j.spec.src.p} → ${label(j.spec.dst.s)}:/${j.spec.dst.p}${j.error ? "\n" + j.error : ""}`}>
                  {OPS[j.op]} {base(j.spec.src.p)}{j.spec.dir ? "/" : ""} <span className="text-faint">{label(j.spec.src.s)} → {label(j.spec.dst.s)}{j.spec.dst.p ? `/${j.spec.dst.p}` : ""}</span>
                  {j.state === "running" && j.phase ? <span className="text-faint"> · {PHASE[j.phase] ?? j.phase}{j.speed ? ` ${bytes(j.speed, 1)}/s` : ""}{j.current ? ` · ${base(j.current)}` : ""}</span> : null}
                  {j.error ? <span className="text-red"> · {j.error}</span> : null}
                  {j.state === "done" && !j.left_out && j.left_out_min ? <span className="text-amber"> · 可能有项目{j.op === "move" ? "留在原处" : "没有复制"}（没有统计完：文件夹太多、太慢或读取失败）</span> : null}
                  {j.state === "done" && j.left_out ? <span className="text-amber" title="凭据文件或文件夹、skill 的状态文件、没有权限读的文件夹，或目标系统存不下的名字（如复制到 Windows 时带冒号的文件名）；一个文件夹算一项"> · {j.left_out_min ? "至少 " : ""}{j.left_out} 项{j.op === "move" ? "留在原处" : "没有复制"}（受保护、读不了，或目标不支持的名字）</span> : null}
                </span>
                <div className="h-1.5 overflow-hidden rounded bg-white/[0.06]"><div className={`h-full origin-left transition-transform ${j.state === "failed" ? "bg-red" : j.state === "done" ? "bg-green" : "bg-violet"}`} style={{ transform: `scaleX(${pct / 100})` }} /></div>
                <span className="num flex items-center justify-end gap-1 text-faint">
                  {j.state === "running" && j.total ? `${Math.round(pct)}%` : STATE[j.state]}
                  {(j.state === "running" || j.state === "queued") && <button type="button" title="取消" aria-label={`取消任务 ${base(j.spec.src.p)}`} className="rounded px-1 hover:text-red focus-visible:outline-2 focus-visible:outline-violet" onClick={() => void post("/cancel", { id: j.id })}>×</button>}
                </span>
              </div>
            );
          })]}
        </div>
      </div>
      <Preview target={preview} back={previewBack} onClose={() => setPreview(null)} />
      <ReaderPanel />
      <AuditLog open={showLog} onClose={() => setShowLog(false)} label={label} />
      <SpaceSheet target={space} onClose={() => setSpace(null)} label={label} onGo={(p) => setSpace((x) => (x ? { ...x, p } : x))} />
      {askNode}
    </div>
  );
}
