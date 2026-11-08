// Notes of the Obsidian vault (storage nas-obsidian: .md and .canvas) open in a small window on the 文件
// page instead of the plain preview (user, 2026-11-07: "不要重开一个页面，dashboard里面一个小窗口就行").
// The window can be dragged, resized, minimised and maximised and remembers where it was; on phones it is
// a bottom sheet above the bottom navigation.
//
// The window renders the note itself (md-lite.tsx) and edits it in a plain textarea. It framed the web
// Obsidian (obsidian.dev) until 2026-11-07, but that frame is redirected to Authentik's login, which
// refuses to be framed (X-Frame-Options DENY), and the user chose a native view over loosening that. So
// everything here, reads, saves, images and link lookups, goes same-origin through /api/files with the
// dashboard's own session (obsidian-vault.ts); an expired session shows 「登录已过期 · 重新登录」 and keeps
// unsaved text across the login in sessionStorage.
//
// Saving never clobbers an edit made meanwhile in the Obsidian app, by Syncthing or by an agent: the note's
// version (filehub's ETag on /file) goes with the upload as if_match, and filehub refuses with 409 when the
// file changed (homelab develop.md 23.1). The window then offers the server version (your text stays in a
// side box to copy) or 仍要覆盖. What an overwrite replaces goes to the storage's .trash as usual.
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { IconClose } from "../components/icons";
import { CanvasPreview, Markdown, type MdCtx } from "./md-lite";
import {
  baseOf, dirOf, dropDraft, Expired, fileUrl, forgetLookups, isImage, isNote, onExpired, relogin, resolveLink, saveDraft,
  takeDraft, VAULT, vfetch, type Draft,
} from "./obsidian-vault";

export const OBSIDIAN_STORAGE = VAULT;
const WEB = "https://obsidian.dev.example.com/";
const LOCAL_VAULT = "Demo Vault";
const isMac = typeof navigator !== "undefined" && /Mac/i.test(navigator.platform || navigator.userAgent);
const MAX_BYTES = 2 << 20; // larger notes open read-only (their first 2 MB)
const STORE = "dashboard.obsidian-panel";
const OPEN = "obsidian-panel-open";

export const isObsidianNote = (s: string, p: string) => s === OBSIDIAN_STORAGE && /\.(md|canvas)$/i.test(p);

// Call from the click handler: shows the note in the panel.
export function openInObsidian(p: string) {
  window.dispatchEvent(new CustomEvent(OPEN, { detail: { p } }));
}

// 在 Obsidian 里打开: the web Obsidian in a new tab; the running app is asked to switch to the note first.
function askAppToShow(p: string) {
  fetch("/api/obsidian/open", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" },
    body: JSON.stringify({ p }),
    redirect: "manual",
  }).catch(() => { /* the new tab opens anyway */ });
}

const localLink = (p: string) =>
  `obsidian://open?vault=${encodeURIComponent(LOCAL_VAULT)}&file=${encodeURIComponent(p.replace(/^\/+/, "").replace(/\.md$/i, ""))}`;

// ---------------------------------------------------------------- geometry

type Rect = { x: number; y: number; w: number; h: number };
const MIN_W = 360;
const MIN_H = 240;
const GAP = 8;
const FOOT = 36; // the desktop status line (28 px) and a little air
const viewport = () => ({ vw: window.innerWidth, vh: window.innerHeight });

function clamp(r: Rect): Rect {
  const { vw, vh } = viewport();
  const w = Math.max(Math.min(r.w, vw - 2 * GAP), Math.min(MIN_W, vw - 2 * GAP));
  const h = Math.max(Math.min(r.h, vh - GAP - FOOT), Math.min(MIN_H, vh - GAP - FOOT));
  const x = Math.min(Math.max(r.x, GAP), vw - w - GAP);
  const y = Math.min(Math.max(r.y, GAP), vh - h - FOOT);
  return { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) };
}

function defaultRect(): Rect {
  const { vw, vh } = viewport();
  const w = Math.min(760, vw - 2 * GAP);
  const h = Math.min(540, vh - 120);
  return clamp({ x: vw - w - 24, y: vh - h - FOOT - 16, w, h });
}

function loadState(): { rect: Rect; max: boolean } {
  try {
    const j = JSON.parse(localStorage.getItem(STORE) || "null");
    if (j && [j.x, j.y, j.w, j.h].every((v) => typeof v === "number" && Number.isFinite(v)))
      return { rect: clamp({ x: j.x, y: j.y, w: j.w, h: j.h }), max: j.max === true };
  } catch { /* private mode, blocked storage, bad JSON: use the default */ }
  return { rect: defaultRect(), max: false };
}

function saveState(rect: Rect, max: boolean) {
  try {
    localStorage.setItem(STORE, JSON.stringify({ ...rect, max }));
  } catch { /* not remembered, nothing else breaks */ }
}

function usePhone() {
  const q = "(max-width: 767.98px)";
  const [phone, setPhone] = useState(() => typeof window !== "undefined" && window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const on = () => setPhone(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return phone;
}

// ---------------------------------------------------------------- links and images inside a note

// Pending or not found: plain text. Found: a button that opens it (notes in this window, other files in a
// new tab).
function VaultLink({ target, label, wiki, dir, onOpen }: { target: string; label: ReactNode; wiki: boolean; dir: string; onOpen: (p: string) => void }) {
  const [hit, setHit] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    setHit(undefined);
    resolveLink(target, dir, wiki).then((p) => alive && setHit(p), () => alive && setHit(null));
    return () => { alive = false; };
  }, [target, dir, wiki]);
  if (!hit) return <span data-link={hit === null ? "missing" : "pending"} title={hit === null ? `${target}（库里没有）` : undefined}>{label}</span>;
  return (
    <button type="button" data-link="ok" title={hit} onClick={() => onOpen(hit)}
      className="cursor-pointer text-violet underline decoration-violet/40 underline-offset-2 hover:decoration-violet focus-visible:outline-2 focus-visible:outline-violet">
      {label}
    </button>
  );
}

function VaultEmbed({ target, alt, width, wiki, dir, onOpen }: { target: string; alt: string; width: number | null; wiki: boolean; dir: string; onOpen: (p: string) => void }) {
  const [hit, setHit] = useState<string | null | undefined>(undefined);
  const [broken, setBroken] = useState(false);
  useEffect(() => {
    let alive = true;
    setHit(undefined);
    setBroken(false);
    resolveLink(target, dir, wiki).then((p) => alive && setHit(p), () => alive && setHit(null));
    return () => { alive = false; };
  }, [target, dir, wiki]);
  if (hit && isImage(hit) && !broken)
    return <img src={fileUrl(hit)} alt={alt || baseOf(hit)} title={hit} loading="lazy" onError={() => setBroken(true)}
      style={width ? { width } : undefined} className="my-1 inline-block max-w-full rounded-md bg-white/[0.03] align-top" />;
  if (hit && !broken) return <span className="text-faint">〔嵌入 <VaultLink target={target} label={baseOf(hit)} wiki={wiki} dir={dir} onOpen={onOpen} />〕</span>;
  return <span className="text-faint" data-link={hit === undefined ? "pending" : "missing"}>〔{isImage(target) ? "图片" : "嵌入"} {alt || target}〕</span>;
}

// ---------------------------------------------------------------- the note

type Doc = { p: string; base: string; version: string | null; crlf: boolean; cut: boolean };
type Load = { p: string; doc: Doc; text: string } | { p: string; error: string; expired?: boolean };

async function readNote(p: string): Promise<{ doc: Doc; text: string }> {
  const r = await vfetch(fileUrl(p), { headers: { Range: `bytes=0-${MAX_BYTES - 1}` } });
  const version = (r.headers.get("ETag") || "").replace(/^W\//, "").replace(/"/g, "") || null;
  let raw = "";
  let cut = false;
  if (r.status !== 416) { // 416: an empty file
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      throw new Error(r.status === 404 ? "这篇笔记不存在（可能已被移走或删除）" : j.error || `读取失败（${r.status}）`);
    }
    const total = Number((r.headers.get("Content-Range") || "").split("/")[1]);
    raw = await r.text();
    cut = r.status === 206 && total > MAX_BYTES;
  }
  const crlf = raw.includes("\r\n");
  const text = crlf ? raw.replace(/\r\n/g, "\n") : raw;
  return { doc: { p, base: text, version, crlf, cut }, text };
}

type Ask = { why: string; go: () => void };
type Clash = { gone: boolean; current: string | null; unknown?: boolean };
type Edge = "e" | "s" | "w" | "se" | "sw";

// Mounted once on the 文件 page.
export function ObsidianPanel() {
  const phone = usePhone();
  const [stack, setStack] = useState<string[]>([]); // notes opened through links; the last one is shown
  const [load, setLoad] = useState<Load | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [text, setText] = useState("");
  const [mode, setMode] = useState<"view" | "edit">("view");
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ kind: "ok" | "err"; msg: string } | null>(null); // footer message
  const [clash, setClash] = useState<Clash | null>(null);
  const [side, setSide] = useState<string | null>(null); // your text, kept when the server version was loaded
  const [ask, setAsk] = useState<Ask | null>(null);
  const [expired, setExpired] = useState(false);
  const [restore, setRestore] = useState<Draft | null>(null);
  const [min, setMin] = useState(false);
  const [geo, setGeo] = useState(loadState);
  const panelRef = useRef<HTMLDivElement>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);
  const back = useRef<HTMLElement | null>(null);
  const leaving = useRef(false); // going to the login page: the unsaved text is in sessionStorage already
  const current = stack[stack.length - 1] ?? null;
  const open = current !== null;
  const doc = load && "doc" in load && load.p === current ? load.doc : null;
  const dirty = !!doc && text !== doc.base;
  const dirtyRef = useRef(false);
  dirtyRef.current = dirty;

  // Anything that would drop unsaved text asks first.
  const guard = useCallback((why: string, go: () => void) => {
    if (dirtyRef.current) setAsk({ why, go });
    else go();
  }, []);

  useEffect(() => {
    const on = (e: Event) => {
      const p = (e as CustomEvent<{ p: string }>).detail.p;
      if (!panelRef.current?.contains(document.activeElement))
        back.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setMin(false);
      guard("打开另一篇笔记", () => { forgetLookups(); setStack([p]); setReloadKey((k) => k + 1); });
    };
    window.addEventListener(OPEN, on);
    return () => window.removeEventListener(OPEN, on);
  }, [guard]);

  useEffect(() => onExpired(() => setExpired(true)), []);

  // Back from the login page: the text that was not saved, for the note it belongs to.
  useEffect(() => {
    const d = takeDraft();
    if (d) {
      setRestore(d);
      setStack([d.p]);
    }
  }, []);

  // Each note shown: read it (and again on 载入服务器版本).
  useEffect(() => {
    if (!current) return;
    let alive = true;
    setLoad((l) => (l && l.p === current ? l : null));
    readNote(current)
      .then(({ doc, text }) => {
        if (!alive) return;
        setLoad({ p: current, doc, text });
        setText(text);
        setExpired(false);
      })
      .catch((e: Error) => alive && setLoad({ p: current, error: e.message || "读取失败", expired: e instanceof Expired }));
    return () => { alive = false; };
  }, [current, reloadKey]);

  // A new note starts in 预览 with nothing pending. A restore offer belongs to its own note only (it stays
  // in sessionStorage and is offered again on the next visit).
  useEffect(() => {
    if (current) setRestore((r) => (r && r.p === current ? r : null)); // (null: the mount, before the draft's note opens)
    setMode("view");
    setClash(null);
    setSide(null);
    setNote(null);
    setAsk(null);
  }, [current]);

  // Leaving the page with unsaved text: the browser asks too.
  useEffect(() => {
    if (!dirty) return;
    const on = (e: BeforeUnloadEvent) => {
      if (leaving.current) return;
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", on);
    return () => window.removeEventListener("beforeunload", on);
  }, [dirty]);

  const close = useCallback(() => {
    setStack([]);
    setLoad(null);
    setText("");
    setAsk(null);
    setClash(null);
    setSide(null);
    setRestore(null);
    if (back.current?.isConnected) back.current.focus();
  }, []);

  const save = useCallback(async (force = false): Promise<boolean> => {
    if (!doc || saving) return false;
    const mine = text;
    if (/\.canvas$/i.test(doc.p)) {
      try { JSON.parse(mine); } catch {
        setNote({ kind: "err", msg: "白板内容不是有效的 JSON，没有保存" });
        return false;
      }
    }
    if (!force && !doc.version) { // no version to check against: say so instead of overwriting blindly
      setClash({ gone: false, current: null, unknown: true });
      return false;
    }
    setSaving(true);
    setNote(null);
    try {
      const q = new URLSearchParams({ s: VAULT, p: dirOf(doc.p), name: baseOf(doc.p), overwrite: "1" });
      if (!force && doc.version) q.set("if_match", doc.version);
      const body = new Blob([doc.crlf ? mine.replace(/\n/g, "\r\n") : mine], { type: "application/octet-stream" });
      const r = await vfetch(`/api/files/upload?${q}`, { method: "PUT", headers: { "X-Requested-With": "dashboard" }, body });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok !== false) {
        let version: string | null = typeof j.version === "string" ? j.version : null;
        if (!version) version = await readNote(doc.p).then((x) => x.doc.version, () => null);
        setLoad((l) => (l && "doc" in l && l.p === doc.p ? { ...l, doc: { ...l.doc, base: mine, version } } : l));
        setClash(null);
        setNote({ kind: "ok", msg: `已保存 ${new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}` });
        return true;
      }
      if (r.status === 409 && j.stale) {
        setClash({ gone: j.version == null, current: j.version ?? null });
        return false;
      }
      setNote({ kind: "err", msg: j.error || `保存失败（${r.status}）` });
      return false;
    } catch (e) {
      if (!(e instanceof Expired)) setNote({ kind: "err", msg: (e as Error).message || "保存失败" });
      return false;
    } finally {
      setSaving(false);
    }
  }, [doc, saving, text]);

  // 载入服务器版本: your text goes to the side box, the editor gets what is on disk now.
  const takeServer = () => {
    setSide(text);
    setClash(null);
    setReloadKey((k) => k + 1);
  };

  const reLogin = () => {
    if (doc && dirty) saveDraft({ p: doc.p, text, version: doc.version, base: doc.base, crlf: doc.crlf, at: Date.now() });
    leaving.current = true;
    relogin();
  };

  const applyRestore = () => {
    if (!restore || !doc || restore.p !== doc.p) return;
    // The version the text was based on, not the one just read: a change made meanwhile still conflicts.
    setLoad((l) => (l && "doc" in l ? { ...l, doc: { ...l.doc, version: restore.version, base: restore.base, crlf: restore.crlf } } : l));
    setText(restore.text);
    setMode("edit");
    setRestore(null);
    dropDraft();
  };
  const discardRestore = () => {
    setRestore(null);
    dropDraft();
  };

  const openLink = useCallback((p: string) => {
    if (isNote(p)) guard("打开链接的笔记", () => setStack((s) => [...s, p]));
    else window.open(fileUrl(p), "_blank", "noopener");
  }, [guard]);
  const goBack = () => guard("返回上一篇", () => setStack((s) => s.slice(0, -1)));
  const tryClose = () => guard("关闭", close);

  const ctx: MdCtx | undefined = useMemo(() => {
    if (!current) return undefined;
    const dir = dirOf(current);
    return {
      link: (target, label, wiki, key) => <VaultLink key={key} target={target} label={label} wiki={wiki} dir={dir} onOpen={openLink} />,
      embed: (target, alt, width, wiki, key) => <VaultEmbed key={key} target={target} alt={alt} width={width} wiki={wiki} dir={dir} onOpen={openLink} />,
    };
  }, [current, openLink]);

  // Esc: closes the unsaved-changes question first, else closes (asking when there is unsaved text).
  // Ctrl/Cmd+S saves.
  useEffect(() => {
    if (!open) return;
    const on = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s" && panelRef.current?.contains(document.activeElement)) {
        e.preventDefault();
        if (dirty) void save();
        return;
      }
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector('[role="dialog"][data-state="open"]')) return;
      if (ask) { setAsk(null); return; }
      tryClose();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

  useEffect(() => {
    if (open) panelRef.current?.focus({ preventScroll: true });
  }, [open]);

  useEffect(() => {
    if (mode === "edit") areaRef.current?.focus({ preventScroll: true });
  }, [mode]);

  // Keep the window on screen when the browser window shrinks.
  useEffect(() => {
    const on = () => setGeo((g) => ({ ...g, rect: clamp(g.rect) }));
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);

  // Drag by the title bar, resize by the edges (desktop only; a phone gets a fixed sheet).
  const drag = useRef<{ edge: Edge | "move"; px: number; py: number; r: Rect } | null>(null);
  const start = (edge: Edge | "move") => (e: RPointerEvent<HTMLElement>) => {
    if (phone || geo.max || e.button !== 0) return;
    if (edge === "move" && (e.target as HTMLElement).closest("button, a")) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { edge, px: e.clientX, py: e.clientY, r: geo.rect };
  };
  const move = (e: RPointerEvent<HTMLElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.px;
    const dy = e.clientY - d.py;
    const r = { ...d.r };
    if (d.edge === "move") { r.x += dx; r.y += dy; } else {
      if (d.edge.includes("e")) r.w = Math.max(MIN_W, d.r.w + dx);
      if (d.edge.includes("s")) r.h = Math.max(MIN_H, d.r.h + dy);
      if (d.edge.includes("w")) { const w = Math.max(MIN_W, d.r.w - dx); r.x = d.r.x + d.r.w - w; r.w = w; }
    }
    const c = clamp(min && d.edge === "move" ? { ...r, h: d.r.h } : r);
    setGeo((g) => ({ ...g, rect: c }));
  };
  const end = () => {
    if (!drag.current) return;
    drag.current = null;
    setGeo((g) => { saveState(g.rect, g.max); return g; });
  };
  const toggleMax = () => setGeo((g) => { const n = { ...g, max: !g.max }; saveState(n.rect, n.max); return n; });

  if (!current) return null;
  const name = baseOf(current);
  const canvas = /\.canvas$/i.test(current);
  const max = geo.max && !min;
  const box = phone
    ? `inset-x-2 ${max ? "top-2" : ""} bottom-[calc(max(12px,env(safe-area-inset-bottom))+72px)] ${max || min ? "" : "h-[min(70dvh,600px)]"}`
    : max ? "inset-x-2 top-2 bottom-9" : "";
  const style = phone || max ? undefined : { left: geo.rect.x, top: geo.rect.y, width: geo.rect.w, height: min ? undefined : geo.rect.h };
  const resizable = !phone && !max && !min;
  const failed = load && "error" in load && load.p === current ? load : null;
  const readOnly = !doc || doc.cut;
  const iconBtn = "rounded-md px-2 py-1 text-[13px] leading-none text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet";
  const status = saving ? "保存中…"
    : note ? note.msg
    : !doc ? (failed ? failed.error : "读取中…")
    : doc.cut ? "只读：笔记超过 2 MB，只显示前 2 MB"
    : dirty ? "有未保存的修改" : mode === "edit" ? "没有修改" : "预览";

  // In a portal: the page's entrance animation (.rise > *) and main's stacking context stay out of it.
  return createPortal(
    <div ref={panelRef} role="dialog" aria-modal="false" aria-label={`Obsidian · ${name}`} tabIndex={-1} data-obsidian-panel=""
      style={style}
      className={`card fixed z-40 flex flex-col overflow-hidden bg-[#140f2a] shadow-[0_18px_60px_rgb(0_0_0/0.55)] outline-none ${box}`}>
      <div onPointerDown={start("move")} onPointerMove={move} onPointerUp={end} onPointerCancel={end}
        onDoubleClick={(e) => { if (!phone && !(e.target as HTMLElement).closest("button, a")) toggleMax(); }}
        className={`flex shrink-0 items-center gap-1.5 border-b border-line py-1.5 pr-1.5 pl-3 select-none ${phone || max ? "" : "cursor-move"}`}>
        {stack.length > 1 && (
          <button type="button" className={iconBtn} aria-label="返回上一篇" title={`返回 ${baseOf(stack[stack.length - 2])}`} onClick={goBack}>←</button>
        )}
        <span aria-hidden className={`size-2 shrink-0 rounded-full ${dirty ? "bg-amber" : doc ? "bg-green" : "bg-faint"}`} />
        <span className="label shrink-0 text-violet">obsidian</span>
        <span className="min-w-0 flex-1 truncate text-[12px] text-ink" title={current}>{name}{dirty ? " ·" : ""}</span>
        <div role="group" aria-label="显示方式" className="flex shrink-0 rounded-md border border-line p-0.5 text-[11px]">
          {(["view", "edit"] as const).map((m) => (
            <button key={m} type="button" aria-pressed={mode === m} disabled={m === "edit" && readOnly}
              onClick={() => setMode(m)}
              className={`rounded px-2 py-0.5 disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-violet ${mode === m ? "bg-white/10 text-ink" : "text-muted hover:text-ink"}`}>
              {m === "view" ? "预览" : "编辑"}
            </button>
          ))}
        </div>
        <button type="button" className={iconBtn} aria-label={min ? "还原" : "最小化"} title={min ? "还原" : "最小化"} onClick={() => setMin((m) => !m)}>{min ? "▢" : "—"}</button>
        <button type="button" className={iconBtn} aria-label={geo.max ? "还原大小" : "最大化"} title={geo.max ? "还原大小" : "最大化"}
          onClick={() => { setMin(false); toggleMax(); }}>{geo.max ? "❐" : "□"}</button>
        <button type="button" className="rounded-md p-1.5 text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet"
          aria-label="关闭" title="关闭（Esc）" onClick={tryClose}><IconClose size={16} /></button>
      </div>

      <div className={`flex min-h-0 flex-1 flex-col ${min ? "hidden" : ""}`}>
        {expired && (
          <div role="alert" data-expired="" className="flex shrink-0 flex-wrap items-center gap-2 border-b border-amber/40 bg-amber/10 px-3 py-2 text-[12px] text-amber">
            <span className="min-w-0 flex-1">登录已过期{dirty ? "，未保存的修改会在重新登录后恢复" : ""}</span>
            <button type="button" className="btn shrink-0" onClick={reLogin}>重新登录</button>
          </div>
        )}
        {restore && doc && restore.p === doc.p && (
          <div role="status" data-restore="" className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line bg-violet/10 px-3 py-2 text-[12px] text-ink">
            <span className="min-w-0 flex-1">重新登录前有未保存的修改（{new Date(restore.at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}）</span>
            <button type="button" className="btn shrink-0" onClick={applyRestore}>恢复未保存的修改</button>
            <button type="button" className="btn shrink-0" onClick={discardRestore}>丢弃</button>
          </div>
        )}
        {ask && (
          <div role="alertdialog" aria-label="有未保存的修改" data-ask="" className="flex shrink-0 flex-wrap items-center gap-2 border-b border-amber/40 bg-amber/10 px-3 py-2 text-[12px] text-amber">
            <span className="min-w-0 flex-1">有未保存的修改，{ask.why}前要保存吗？</span>
            <button type="button" className="btn shrink-0" disabled={saving} onClick={async () => { const go = ask.go; if (await save()) { setAsk(null); go(); } }}>保存</button>
            <button type="button" className="btn shrink-0" onClick={() => { const go = ask.go; setAsk(null); setText(doc?.base ?? ""); go(); }}>不保存</button>
            <button type="button" className="btn shrink-0" onClick={() => setAsk(null)}>取消</button>
          </div>
        )}
        {clash && (
          <div role="alert" data-clash="" className="flex shrink-0 flex-wrap items-center gap-2 border-b border-red/40 bg-red/10 px-3 py-2 text-[12px] text-ink">
            <span className="min-w-0 flex-1">
              {clash.unknown ? "读不到这篇笔记的版本，没法确认别处是否改过它。"
                : clash.gone ? "这篇笔记在你打开之后被删除或移走了，没有保存。"
                : "这篇笔记在你打开之后被别处改过（Obsidian、同步或 agent），没有保存。"}
            </span>
            {!clash.gone && !clash.unknown && <button type="button" className="btn shrink-0" onClick={takeServer}>载入服务器版本</button>}
            <button type="button" className="btn shrink-0" disabled={saving} onClick={() => void save(true)}>{clash.gone ? "仍要保存" : "仍要覆盖"}</button>
            <button type="button" className="btn shrink-0" onClick={() => setClash(null)}>取消</button>
          </div>
        )}
        {side !== null && (
          <div data-side="" className="flex shrink-0 flex-col gap-1 border-b border-line px-3 py-2 text-[11px]">
            <div className="flex items-center gap-2">
              <span className="min-w-0 flex-1 text-faint">已载入服务器版本。你之前的文字在这里，可以复制回去：</span>
              <button type="button" className="btn shrink-0" onClick={() => { void navigator.clipboard?.writeText(side).then(() => setNote({ kind: "ok", msg: "已复制你的文字" }), () => setNote({ kind: "err", msg: "复制失败，请手动选中复制" })); }}>复制</button>
              <button type="button" className="btn shrink-0" onClick={() => setSide(null)}>收起</button>
            </div>
            <textarea readOnly value={side} aria-label="你之前的文字" rows={4}
              className="num w-full resize-y rounded-md border border-line bg-[#0b0817] px-2 py-1 text-[12px] text-muted outline-none" />
          </div>
        )}

        <div className="relative min-h-0 flex-1">
          {!doc ? (
            <div className="p-4 text-[12px]">
              {failed ? <p className="text-amber">{failed.error}</p> : <p className="text-faint">读取中…</p>}
            </div>
          ) : mode === "edit" ? (
            <textarea ref={areaRef} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} aria-label={`编辑 ${name}`}
              className="num absolute inset-0 size-full resize-none bg-[#0b0817] px-4 py-3 text-[12.5px] leading-relaxed text-ink outline-none" />
          ) : (
            <div className="scroll-thin absolute inset-0 overflow-auto px-4 py-3" role="region" tabIndex={0} aria-label="预览" data-preview="">
              {canvas ? <CanvasPreview text={text} ctx={ctx} /> : <Markdown text={text} ctx={ctx} />}
            </div>
          )}
        </div>
      </div>

      <div className={`flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-t border-line px-3 py-1.5 text-[11px] ${min ? "hidden" : ""}`}>
        <span role="status" data-status="" className={`min-w-0 flex-1 truncate max-md:basis-full ${note?.kind === "err" || (failed && !doc) ? "text-amber" : dirty ? "text-ink" : "text-faint"}`}>{status}</span>
        <button type="button" className="btn shrink-0" disabled={!dirty || saving || readOnly} onClick={() => void save()} title="保存（⌘S / Ctrl+S）">保存</button>
        <a className="btn shrink-0" href={WEB} target="_blank" rel="noopener" onClick={() => askAppToShow(current)}>在 Obsidian 里打开</a>
        {isMac && <a className="btn shrink-0" href={localLink(current)}>本机 Obsidian</a>}
      </div>

      {resizable && (["e", "s", "w", "se", "sw"] as Edge[]).map((edge) => (
        <div key={edge} aria-hidden onPointerDown={start(edge)} onPointerMove={move} onPointerUp={end} onPointerCancel={end}
          className={{
            e: "absolute top-10 right-0 bottom-4 w-2 cursor-ew-resize",
            w: "absolute top-10 bottom-4 left-0 w-2 cursor-ew-resize",
            s: "absolute right-4 bottom-0 left-4 h-2 cursor-ns-resize",
            se: "absolute right-0 bottom-0 size-4 cursor-nwse-resize",
            sw: "absolute bottom-0 left-0 size-4 cursor-nesw-resize",
          }[edge]} />
      ))}
    </div>,
    document.body,
  );
}
