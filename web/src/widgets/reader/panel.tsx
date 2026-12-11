// The reader panel of the 文件 page: every file the page can show opens in this one small window, whatever
// its type (user, 2026-11-07: "不要重开一个页面，dashboard里面一个小窗口就行", and later "我想要阅读器都是这个
// 效果，无论pdf还是主流文本"). The window can be dragged, resized, minimised and maximised and remembers where
// it was; on phones it is a bottom sheet above the bottom navigation. Opening a file never opens a tab.
//
// One shell, one body per kind (kinds.ts):
//   note      Obsidian notes (.md, .canvas on nas-obsidian): rendered by md-lite.tsx with wikilinks and
//             images resolved in the vault; footer links to the web and local Obsidian app
//   markdown  .md elsewhere: rendered by md-lite.tsx, relative images from the same storage
//   text      plain text and source code, lightly highlighted (highlight.ts, loaded on demand); HTML and
//             XML are shown as source, never rendered
//   csv       CSV/TSV as a table, with the raw text a toggle away
//   pdf       pdf.js (pdf-body.tsx, loaded on demand), or the browser's viewer in a same-origin iframe
//   image, video (../video-preview.tsx, with its Jellyfin fallback), audio
//
// The four text kinds can be edited (预览/编辑, ⌘S/Ctrl+S) when the storage is writable, the file is UTF-8
// and under 2 MB (larger files open read-only, their first 2 MB). The window framed the web Obsidian
// (obsidian.dev) until 2026-11-07, but that frame is redirected to Authentik's login, which refuses to be
// framed (X-Frame-Options DENY), and the user chose a native view over loosening that. So everything here,
// reads, saves, images and link lookups, goes same-origin through /api/files with the dashboard's own session
// (obsidian-vault.ts); an expired session shows 「登录已过期 · 重新登录」 and keeps unsaved text across the
// login in sessionStorage.
//
// Saving never clobbers an edit made meanwhile in the Obsidian app, by Syncthing or by an agent: the file's
// version (filehub's ETag on /file) goes with the upload as if_match, and filehub refuses with 409 when the
// file changed (homelab develop.md 23.1). The window then offers the server version (your text stays in a
// side box to copy) or 仍要覆盖. What an overwrite replaces goes to the storage's .trash as usual.
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { IconClose } from "../../components/icons";
import { CanvasPreview, Markdown, type MdCtx } from "../md-lite";
import {
  baseOf, dirOf, dropDraft, Expired, fileUrlOf, forgetLookups, isImage, normalize, onExpired, relogin, resolveLink, saveDraft,
  takeDraft, VAULT, vfetch, type Draft,
} from "../obsidian-vault";
import { VideoPreview } from "../video-preview";
import { CsvBody, ImageBody, TextBody } from "./bodies";
import { readDoc, storageReadonly, type Doc } from "./doc";
import { canRead, editableKind, extOf, langOf, readerKind, type ReaderKind } from "./kinds";

const PdfBody = lazy(() => import("./pdf-body"));

export { canRead };
export const OBSIDIAN_STORAGE = VAULT;
const WEB = "https://obsidian.dev.example.com/";
const LOCAL_VAULT = "Demo Vault";
const isMac = typeof navigator !== "undefined" && /Mac/i.test(navigator.platform || navigator.userAgent);
const STORE = "dashboard.obsidian-panel"; // the window's place (kept from the notes-only panel)
const OPEN = "reader-panel-open";

export const isObsidianNote = (s: string, p: string) => readerKind(s, p) === "note";

// Call from the click handler: shows the file in the panel.
export function openReader(s: string, p: string) {
  window.dispatchEvent(new CustomEvent(OPEN, { detail: { s, p } }));
}
export const openInObsidian = (p: string) => openReader(VAULT, p);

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

// A file that is not readable here, linked from a note: download it (never a new tab).
function download(s: string, p: string) {
  const a = document.createElement("a");
  a.href = fileUrlOf(s, p, true);
  a.download = baseOf(p);
  document.body.appendChild(a);
  a.click();
  a.remove();
}

const LABEL: Record<ReaderKind, string> = { note: "obsidian", markdown: "markdown", text: "text", csv: "table", pdf: "pdf", image: "image", video: "video", audio: "audio" };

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

// Pending or not found: plain text. Found: a button that opens it in this window (or downloads a file the
// window cannot show).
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
    return <img src={fileUrlOf(VAULT, hit)} alt={alt || baseOf(hit)} title={hit} loading="lazy" onError={() => setBroken(true)}
      style={width ? { width } : undefined} className="my-1 inline-block max-w-full rounded-md bg-white/[0.03] align-top" />;
  if (hit && !broken) return <span className="text-faint">〔嵌入 <VaultLink target={target} label={baseOf(hit)} wiki={wiki} dir={dir} onOpen={onOpen} />〕</span>;
  return <span className="text-faint" data-link={hit === undefined ? "pending" : "missing"}>〔{isImage(target) ? "图片" : "嵌入"} {alt || target}〕</span>;
}

// A Markdown file outside the vault: relative links and images within the same storage, no lookups.
function plainCtx(s: string, dir: string, onOpen: (s: string, p: string) => void): MdCtx {
  const at = (t: string) => normalize(t.startsWith("/") ? t : `${dir}/${t.split("#")[0]}`);
  return {
    link: (target, label, _wiki, key) => {
      const p = at(target);
      return p ? <button key={key} type="button" data-link="ok" title={p} onClick={() => onOpen(s, p)}
        className="cursor-pointer text-violet underline decoration-violet/40 underline-offset-2 hover:decoration-violet">{label}</button>
        : <span key={key}>{label}</span>;
    },
    embed: (target, alt, width, _wiki, key) => {
      const p = at(target);
      return p && isImage(p) ? <img key={key} src={fileUrlOf(s, p)} alt={alt || baseOf(p)} title={p} loading="lazy" style={width ? { width } : undefined}
        className="my-1 inline-block max-w-full rounded-md bg-white/[0.03] align-top" />
        : <span key={key} className="text-faint">〔嵌入 {alt || target}〕</span>;
    },
  };
}

// ---------------------------------------------------------------- the panel

type Ref = { s: string; p: string };
type Load = { key: string; doc: Doc; text: string } | { key: string; error: string; expired?: boolean };
type Ask = { why: string; go: () => void };
type Clash = { gone: boolean; current: string | null; unknown?: boolean };
type Edge = "e" | "s" | "w" | "se" | "sw";
const keyOf = (r: Ref | null) => (r ? `${r.s}\u0000${r.p}` : "");

// Mounted once on the 文件 page.
export function ReaderPanel() {
  const phone = usePhone();
  const [stack, setStack] = useState<Ref[]>([]); // files opened through links; the last one is shown
  const [load, setLoad] = useState<Load | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [text, setText] = useState("");
  const [mode, setMode] = useState<"view" | "edit">("view");
  const [writable, setWritable] = useState<{ s: string; ok: boolean } | null>(null);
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
  const curKey = keyOf(current);
  const kind = current ? readerKind(current.s, current.p) : null;
  const isText = !!kind && editableKind(kind);
  const open = current !== null;
  const doc = load && "doc" in load && load.key === curKey ? load.doc : null;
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
      const { s, p } = (e as CustomEvent<Ref>).detail;
      if (!panelRef.current?.contains(document.activeElement))
        back.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setMin(false);
      guard("打开另一个文件", () => { forgetLookups(); setStack([{ s, p }]); setReloadKey((k) => k + 1); });
    };
    window.addEventListener(OPEN, on);
    return () => window.removeEventListener(OPEN, on);
  }, [guard]);

  useEffect(() => onExpired(() => setExpired(true)), []);

  // Back from the login page: the text that was not saved, for the file it belongs to.
  useEffect(() => {
    const d = takeDraft();
    if (d && canRead(d.s, d.p)) {
      setRestore(d);
      setStack([{ s: d.s, p: d.p }]);
    }
  }, []);

  // Each text file shown: read it (and again on 载入服务器版本).
  useEffect(() => {
    if (!current || !isText) return;
    let alive = true;
    const key = keyOf(current);
    setLoad((l) => (l && l.key === key ? l : null));
    readDoc(current.s, current.p)
      .then(({ doc, text }) => {
        if (!alive) return;
        setLoad({ key, doc, text });
        setText(text);
        setExpired(false);
      })
      .catch((e: Error) => alive && setLoad({ key, error: e.message || "读取失败", expired: e instanceof Expired }));
    return () => { alive = false; };
  }, [curKey, isText, reloadKey]); // eslint-disable-line react-hooks/exhaustive-deps -- curKey stands for current

  // Whether the file's storage takes writes (read-only storages get no 编辑). Asked again for every file
  // (storageReadonly caches a good answer), so a failure while filehub restarted does not stick.
  useEffect(() => {
    if (!current || !isText) return;
    let alive = true;
    const s = current.s;
    storageReadonly(s).then((ro) => alive && setWritable({ s, ok: !ro }));
    return () => { alive = false; };
  }, [current?.s, current?.p, isText, reloadKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // A new file starts in 预览 with nothing pending. A restore offer belongs to its own file only (it stays
  // in sessionStorage and is offered again on the next visit).
  useEffect(() => {
    if (current) setRestore((r) => (r && r.s === current.s && r.p === current.p ? r : null)); // (null: the mount, before the draft's file opens)
    setMode("view");
    setClash(null);
    setSide(null);
    setNote(null);
    setAsk(null);
  }, [curKey]); // eslint-disable-line react-hooks/exhaustive-deps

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

  const roWhy = !doc ? null
    : doc.cut ? "只读：文件超过 2 MB，只显示前 2 MB"
    : doc.enc !== "utf-8" ? `只读：${doc.enc.toUpperCase()} 编码（保存会改成 UTF-8）`
    : doc.noWrite === "trash" ? "只读：回收站里的文件"
    : doc.noWrite ? "只读：skill、Claude 配置或自动执行的位置"
    : !writable || writable.s !== doc.s ? "…"
    : !writable.ok ? "只读存储" : null;
  const editable = isText && !!doc && roWhy === null;

  const save = useCallback(async (force = false): Promise<boolean> => {
    if (!doc || saving || !editable) return false;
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
      const q = new URLSearchParams({ s: doc.s, p: dirOf(doc.p), name: baseOf(doc.p), overwrite: "1" });
      if (!force && doc.version) q.set("if_match", doc.version);
      const out = (doc.bom ? "﻿" : "") + (doc.crlf ? mine.replace(/\n/g, "\r\n") : mine);
      const body = new Blob([out], { type: "application/octet-stream" });
      const r = await vfetch(`/api/files/upload?${q}`, { method: "PUT", headers: { "X-Requested-With": "dashboard" }, body });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok !== false) {
        let version: string | null = typeof j.version === "string" ? j.version : null;
        if (!version) version = await readDoc(doc.s, doc.p).then((x) => x.doc.version, () => null);
        const key = keyOf(doc);
        setLoad((l) => (l && "doc" in l && l.key === key ? { ...l, doc: { ...l.doc, base: mine, version } } : l));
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
  }, [doc, saving, text, editable]);

  // 载入服务器版本: your text goes to the side box, the editor gets what is on disk now.
  const takeServer = () => {
    setSide(text);
    setClash(null);
    setReloadKey((k) => k + 1);
  };

  const reLogin = () => {
    if (doc && dirty) saveDraft({ s: doc.s, p: doc.p, text, version: doc.version, base: doc.base, crlf: doc.crlf, bom: doc.bom, at: Date.now() });
    leaving.current = true;
    relogin();
  };

  const applyRestore = () => {
    if (!restore || !doc || restore.s !== doc.s || restore.p !== doc.p) return;
    // The version the text was based on, not the one just read: a change made meanwhile still conflicts.
    setLoad((l) => (l && "doc" in l ? { ...l, doc: { ...l.doc, version: restore.version, base: restore.base, crlf: restore.crlf, bom: restore.bom } } : l));
    setText(restore.text);
    setMode("edit");
    setRestore(null);
    dropDraft();
  };
  const discardRestore = () => {
    setRestore(null);
    dropDraft();
  };

  const openAt = useCallback((s: string, p: string) => {
    if (canRead(s, p)) guard("打开链接的文件", () => setStack((st) => [...st, { s, p }]));
    else download(s, p);
  }, [guard]);
  const openVault = useCallback((p: string) => openAt(VAULT, p), [openAt]);
  const goBack = () => guard("返回上一个", () => setStack((s) => s.slice(0, -1)));
  const tryClose = () => guard("关闭", close);

  // Phone: the viewer is full screen, so the system back gesture should close it rather than leave 文件.
  // Opening adds a history entry for the same URL; back pops it and closes (unsaved text still asks,
  // and the entry comes back so a second back works). Closing any other way removes the entry again.
  const tryCloseRef = useRef(tryClose);
  tryCloseRef.current = tryClose;
  useEffect(() => {
    if (!phone || !open) return;
    const mark = () => history.pushState({ ...(history.state ?? {}), reader: true }, "");
    if (!history.state?.reader) mark();
    const onPop = () => {
      if (dirtyRef.current) mark();
      tryCloseRef.current();
    };
    window.addEventListener("popstate", onPop);
    return () => {
      window.removeEventListener("popstate", onPop);
      if (history.state?.reader) history.back();
    };
  }, [phone, open]);

  const ctx: MdCtx | undefined = useMemo(() => {
    if (!current) return undefined;
    const dir = dirOf(current.p);
    if (kind === "markdown") return plainCtx(current.s, dir, openAt);
    return {
      link: (target, label, wiki, key) => <VaultLink key={key} target={target} label={label} wiki={wiki} dir={dir} onOpen={openVault} />,
      embed: (target, alt, width, wiki, key) => <VaultEmbed key={key} target={target} alt={alt} width={width} wiki={wiki} dir={dir} onOpen={openVault} />,
    };
  }, [curKey, kind, openAt, openVault]); // eslint-disable-line react-hooks/exhaustive-deps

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

  if (!current || !kind) return null;
  const name = baseOf(current.p);
  const src = fileUrlOf(current.s, current.p);
  const max = geo.max && !min;
  // Phone: full screen above the tab bar (z-50 > its z-30), edge to edge, clear of the notch and home bar.
  const box = phone
    ? "inset-0 z-50 rounded-none! border-0 pt-[var(--safe-top)] pb-[var(--safe-bottom)]"
    : max ? "z-40 top-[calc(0.5rem+var(--safe-top))] right-[calc(0.5rem+var(--safe-right))] bottom-[calc(2.25rem+var(--safe-bottom))] left-[calc(0.5rem+var(--safe-left))]" : "z-40";
  const style = phone || max ? undefined : { left: geo.rect.x, top: geo.rect.y, width: geo.rect.w, height: min ? undefined : geo.rect.h };
  const resizable = !phone && !max && !min;
  const failed = isText && load && "error" in load && load.key === curKey ? load : null;
  const iconBtn = "rounded-md px-2 py-1 max-md:min-w-10 max-md:py-2.5 max-md:text-[16px] text-[13px] leading-none text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet";
  const status = !isText ? (current.s === VAULT ? current.p : `${current.s}:/${current.p}`)
    : saving ? "保存中…"
    : note ? note.msg
    : !doc ? (failed ? failed.error : "读取中…")
    : roWhy && roWhy !== "…" ? roWhy
    : dirty ? "有未保存的修改" : mode === "edit" ? "没有修改" : "预览";
  const editing = mode === "edit" && editable;

  let body: ReactNode;
  if (kind === "pdf") body = <Suspense fallback={<p className="p-4 text-[12px] text-faint">读取中…</p>}><PdfBody key={curKey} s={current.s} p={current.p} /></Suspense>;
  else if (kind === "image") body = <ImageBody key={curKey} src={src} name={name} />;
  else if (kind === "video") body = <VideoPreview key={curKey} s={current.s} p={current.p} src={src} fit />;
  else if (kind === "audio") body = <div className="flex h-full items-center p-4"><audio key={curKey} src={src} controls className="w-full" /></div>;
  else if (!doc) body = <div className="p-4 text-[12px]">{failed ? <p className="text-amber" data-error="">{failed.error}</p> : <p className="text-faint">读取中…</p>}</div>;
  else if (editing) body = (
    <textarea ref={areaRef} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} aria-label={`编辑 ${name}`}
      className="num absolute inset-0 size-full resize-none bg-[#0b0817] px-4 py-3 text-[12.5px] leading-relaxed text-ink outline-none" />
  );
  else if (kind === "csv") body = <CsvBody text={text} tsv={extOf(current.p) === "tsv"} cut={doc.cut} />;
  else if (kind === "text") body = <TextBody text={text} lang={langOf(current.p)} />;
  else body = (
    <div className="scroll-thin absolute inset-0 overflow-auto px-4 py-3" role="region" tabIndex={0} aria-label="预览" data-preview="">
      {/\.canvas$/i.test(current.p) ? <CanvasPreview text={text} ctx={ctx} /> : <Markdown text={text} ctx={ctx} />}
    </div>
  );

  // In a portal: the page's entrance animation (.rise > *) and main's stacking context stay out of it.
  return createPortal(
    <div ref={panelRef} role="dialog" aria-modal="false" aria-label={`${kind === "note" ? "Obsidian" : LABEL[kind]} · ${name}`} tabIndex={-1}
      data-reader-panel="" data-kind={kind} data-obsidian-panel={kind === "note" ? "" : undefined}
      style={style}
      className={`card fixed flex flex-col overflow-hidden bg-[#140f2a] shadow-[0_18px_60px_rgb(0_0_0/0.55)] outline-none ${box}`}>
      <div onPointerDown={start("move")} onPointerMove={move} onPointerUp={end} onPointerCancel={end}
        onDoubleClick={(e) => { if (!phone && !(e.target as HTMLElement).closest("button, a, input")) toggleMax(); }}
        className={`flex shrink-0 items-center gap-1.5 border-b border-line py-1.5 pr-1.5 pl-3 select-none ${phone || max ? "" : "cursor-move"}`}>
        {stack.length > 1 && (
          <button type="button" className={iconBtn} aria-label="返回上一个" title={`返回 ${baseOf(stack[stack.length - 2].p)}`} onClick={goBack}>←</button>
        )}
        <span aria-hidden className={`size-2 shrink-0 rounded-full ${dirty ? "bg-amber" : doc || !isText ? "bg-green" : "bg-faint"}`} />
        <span className="label shrink-0 text-violet">{LABEL[kind]}</span>
        <span className="min-w-0 flex-1 truncate text-[12px] text-ink" title={current.p}>{name}{dirty ? " ·" : ""}</span>
        {editable && (
          <div role="group" aria-label="显示方式" className="flex shrink-0 rounded-md border border-line p-0.5 text-[11px]">
            {(["view", "edit"] as const).map((m) => (
              <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}
                className={`rounded px-2 py-0.5 max-md:px-3 max-md:py-1.5 focus-visible:outline-2 focus-visible:outline-violet ${mode === m ? "bg-white/10 text-ink" : "text-muted hover:text-ink"}`}>
                {m === "view" ? "预览" : "编辑"}
              </button>
            ))}
          </div>
        )}
        {!phone && <>
        <button type="button" className={iconBtn} aria-label={min ? "还原" : "最小化"} title={min ? "还原" : "最小化"} onClick={() => setMin((m) => !m)}>{min ? "▢" : "—"}</button>
        <button type="button" className={iconBtn} aria-label={geo.max ? "还原大小" : "最大化"} title={geo.max ? "还原大小" : "最大化"}
          onClick={() => { setMin(false); toggleMax(); }}>{geo.max ? "❐" : "□"}</button>
        </>}
        <button type="button" className="rounded-md p-1.5 max-md:p-2.5 text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet"
          aria-label="关闭" title="关闭（Esc）" onClick={tryClose}><IconClose size={16} /></button>
      </div>

      <div className={`flex min-h-0 flex-1 flex-col ${min ? "hidden" : ""}`}>
        {expired && (
          <div role="alert" data-expired="" className="flex shrink-0 flex-wrap items-center gap-2 border-b border-amber/40 bg-amber/10 px-3 py-2 text-[12px] text-amber">
            <span className="min-w-0 flex-1">登录已过期{dirty ? "，未保存的修改会在重新登录后恢复" : ""}</span>
            <button type="button" className="btn shrink-0" onClick={reLogin}>重新登录</button>
          </div>
        )}
        {restore && doc && restore.s === doc.s && restore.p === doc.p && (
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
              {clash.unknown ? "读不到这个文件的版本，没法确认别处是否改过它。"
                : clash.gone ? "这个文件在你打开之后被删除或移走了，没有保存。"
                : "这个文件在你打开之后被别处改过（Obsidian、同步或 agent），没有保存。"}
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
        {doc?.cut && (
          <div role="note" data-cut="" className="shrink-0 border-b border-line bg-white/[0.03] px-3 py-1 text-[11px] text-faint">
            文件有 {(doc.size / 1048576).toFixed(1)} MB，只显示前 2 MB，只读。完整内容请下载。
          </div>
        )}

        <div className="relative min-h-0 flex-1">
          {kind === "note" || kind === "markdown" || editing || !doc && isText ? body : <div className="absolute inset-0">{body}</div>}
        </div>
      </div>

      <div className={`flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-t border-line px-3 py-1.5 text-[11px] ${min ? "hidden" : ""}`}>
        <span role="status" data-status="" title={status} className={`min-w-0 flex-1 truncate ${note?.kind === "err" || failed ? "text-amber" : dirty ? "text-ink" : "text-faint"}`}>{status}</span>
        {editable && <button type="button" className="btn shrink-0" disabled={!dirty || saving} onClick={() => void save()} title="保存（⌘S / Ctrl+S）">保存</button>}
        <a className="btn shrink-0" href={fileUrlOf(current.s, current.p, true)} download={name}>下载</a>
        {kind === "note" && <a className="btn shrink-0" href={WEB} target="_blank" rel="noopener" onClick={() => askAppToShow(current.p)}>在 Obsidian 里打开</a>}
        {kind === "note" && isMac && <a className="btn shrink-0" href={localLink(current.p)}>本机 Obsidian</a>}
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
