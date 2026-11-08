// Notes of the Obsidian vault (storage nas-obsidian) open in Obsidian instead of the plain preview
// (user request, 2026-11-07). The web Obsidian is a streamed desktop app with no per-note URL, so the
// backend asks the running app to switch to the note (POST /api/obsidian/open, homelab develop.md
// 19.8). The note then shows in a small window on the 文件 page that frames the web Obsidian, not in a
// new tab (user, 2026-11-07: "不要重开一个页面，dashboard里面一个小窗口就行"). The window can be dragged,
// resized, minimised and maximised and remembers where it was; on phones it is a bottom sheet.
//
// When the web Obsidian cannot be shown the same window falls back to a read-only preview of the note
// (first 256 KB through filehub). What is detected: the helper's health report (/api/obsidian/health:
// Selkies web, the stream server, the compositor, the app) and a frame that does not load in time.
// What cannot be: a frame that loaded but shows a black stream or Authentik's login page (that page
// refuses to be framed; the browser still reports a load), since the page cannot look inside another
// origin. For those the window always offers 只读预览 and 在新窗口登录 Obsidian. On a Mac it also offers
// the local Obsidian app, through an obsidian:// link.
import { useCallback, useEffect, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { createPortal } from "react-dom";
import { IconClose } from "../components/icons";
import { CanvasPreview, Markdown } from "./md-lite";

export const OBSIDIAN_STORAGE = "nas-obsidian";
const WEB = "https://obsidian.dev.example.com/";
const LOCAL_VAULT = "Demo Vault";
const isMac = typeof navigator !== "undefined" && /Mac/i.test(navigator.platform || navigator.userAgent);
const LOAD_TIMEOUT_MS = 20_000;
const PREVIEW_BYTES = 262_144;
const STORE = "dashboard.obsidian-panel";

export const isObsidianNote = (s: string, p: string) => s === OBSIDIAN_STORAGE && /\.(md|canvas)$/i.test(p);

type Result = { p: string; n: number; ok: boolean; error?: string };
type Health = { ok: boolean; web?: boolean; selkies?: boolean; display?: boolean; app?: boolean; error?: string };
const RESULT = "obsidian-open-result";
const OPEN = "obsidian-panel-open";
let seq = 0;

// Call from the click handler. Shows the panel at once and asks the running Obsidian to switch to the
// note; the panel shows whether that worked.
export function openInObsidian(p: string) {
  const n = ++seq;
  window.dispatchEvent(new CustomEvent(OPEN, { detail: { p, n } }));
  const done = (r: Result) => window.dispatchEvent(new CustomEvent<Result>(RESULT, { detail: r }));
  fetch("/api/obsidian/open", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" },
    body: JSON.stringify({ p }),
  })
    .then(async (r) => {
      const j = await r.json().catch(() => ({}));
      done({ p, n, ok: r.ok && j.ok !== false, error: j.error });
    })
    .catch(() => done({ p, n, ok: false, error: "连不上服务器" }));
}

const localLink = (p: string) =>
  `obsidian://open?vault=${encodeURIComponent(LOCAL_VAULT)}&file=${encodeURIComponent(p.replace(/^\/+/, "").replace(/\.md$/i, ""))}`;

function healthReason(h: Health): string {
  if (h.error) return h.error;
  if (h.web === false) return "Obsidian 网页版没有响应";
  if (h.selkies === false) return "画面推流服务没有运行";
  if (h.display === false) return "Obsidian 的显示已断开（黑屏）";
  if (h.app === false) return "Obsidian 程序没有运行";
  return "Obsidian 状态异常";
}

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

// ---------------------------------------------------------------- read-only preview

function NotePreview({ p, attempt }: { p: string; attempt: number }) {
  const [state, setState] = useState<{ text: string; cut: boolean } | { error: string } | null>(null);
  useEffect(() => {
    setState(null);
    let alive = true;
    const q = new URLSearchParams({ s: OBSIDIAN_STORAGE, p });
    fetch(`/api/files/file?${q}`, { headers: { Range: `bytes=0-${PREVIEW_BYTES - 1}` } })
      .then(async (r) => {
        if (r.status === 416) { if (alive) setState({ text: "", cut: false }); return; } // an empty note
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          throw new Error(j.error || `读取失败（${r.status}）`);
        }
        const total = Number((r.headers.get("Content-Range") || "").split("/")[1]);
        const text = await r.text();
        if (alive) setState({ text, cut: r.status === 206 && total > PREVIEW_BYTES });
      })
      .catch((e: Error) => alive && setState({ error: e.message || "读取失败" }));
    return () => { alive = false; };
  }, [p, attempt]);
  if (!state) return <p className="text-[12px] text-faint">读取中…</p>;
  if ("error" in state) return <p className="text-[12px] text-amber">{state.error}</p>;
  return (
    <>
      {state.cut && <p className="label mb-2">只显示前 256 KB</p>}
      {/\.canvas$/i.test(p) ? <CanvasPreview text={state.text} /> : <Markdown text={state.text} />}
    </>
  );
}

// ---------------------------------------------------------------- the panel

type Phase = "checking" | "frame" | "preview";
type Edge = "e" | "s" | "w" | "se" | "sw";

// Mounted once on the 文件 page.
export function ObsidianPanel() {
  const phone = usePhone();
  const [note, setNote] = useState<{ p: string; n: number } | null>(null);
  const [phase, setPhase] = useState<Phase>("checking");
  const [reason, setReason] = useState<string | null>(null); // why the preview is shown; null = chosen by hand
  const [loaded, setLoaded] = useState(false);
  const [frameKey, setFrameKey] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<Result | null>(null);
  const [min, setMin] = useState(false);
  const [geo, setGeo] = useState(loadState);
  const [busy, setBusy] = useState(false); // dragging or resizing: the frame must not eat the pointer
  const panelRef = useRef<HTMLDivElement>(null);
  const back = useRef<HTMLElement | null>(null);
  const current = useRef(0);
  const open = note !== null;

  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent<{ p: string; n: number }>).detail;
      if (!panelRef.current?.contains(document.activeElement))
        back.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      current.current = d.n;
      setNote(d);
      setResult(null);
      setMin(false);
    };
    // Only the answer for the note on show: a slower answer for an earlier click is dropped.
    const onResult = (e: Event) => {
      const r = (e as CustomEvent<Result>).detail;
      if (r.n === current.current) setResult(r);
    };
    window.addEventListener(OPEN, on);
    window.addEventListener(RESULT, onResult);
    return () => {
      window.removeEventListener(OPEN, on);
      window.removeEventListener(RESULT, onResult);
    };
  }, []);

  const fallback = useCallback((why: string | null) => {
    setPhase("preview");
    setReason(why);
    setLoaded(false);
  }, []);

  // Each note (and each 重试): ask the helper first, then frame the web Obsidian. A frame that is
  // already up stays (the note switch happens inside the running app); a broken one goes away.
  useEffect(() => {
    if (!note) return;
    let alive = true;
    setPhase((ph) => (ph === "frame" ? ph : "checking"));
    fetch("/api/obsidian/health")
      .then(async (r) => (r.ok ? ((await r.json()) as Health) : ({ ok: false, error: (await r.json().catch(() => ({}))).error || `看板后端出错（${r.status}）` } as Health)))
      .then((h) => {
        if (!alive) return;
        if (h.ok) {
          setPhase("frame");
          setReason(null);
        } else fallback(healthReason(h));
      })
      .catch(() => alive && fallback("连不上看板后端"));
    return () => { alive = false; };
  }, [note, attempt, fallback]);

  // A frame that has not loaded in time: Obsidian down behind the gateway, or a network that drops it.
  useEffect(() => {
    if (phase !== "frame" || loaded) return;
    const t = window.setTimeout(() => fallback(`Obsidian 网页版 ${LOAD_TIMEOUT_MS / 1000} 秒内没有加载完`), LOAD_TIMEOUT_MS);
    return () => clearTimeout(t);
  }, [phase, loaded, frameKey, fallback]);

  const close = useCallback(() => {
    current.current = 0;
    setNote(null);
    setPhase("checking");
    setLoaded(false);
    setResult(null);
    if (back.current?.isConnected) back.current.focus();
  }, []);

  // Esc closes, unless a dialog of the page is open (it closes first) or focus is inside the frame
  // (keys there belong to Obsidian and never reach this page anyway).
  useEffect(() => {
    if (!open) return;
    const on = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector('[role="dialog"][data-state="open"]')) return;
      close();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [open, close]);

  useEffect(() => {
    if (open) panelRef.current?.focus({ preventScroll: true });
  }, [open]);

  // Keep the window on screen when the browser window shrinks.
  useEffect(() => {
    const on = () => setGeo((g) => ({ ...g, rect: clamp(g.rect) }));
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);

  // 重试 asks the app to switch to the note again too: the first ask may have failed with Obsidian down.
  const retry = () => {
    setLoaded(false);
    setFrameKey((k) => k + 1);
    setAttempt((a) => a + 1);
    if (note) openInObsidian(note.p);
  };
  const toPreview = () => fallback(null);
  const toFrame = () => {
    setPhase("checking");
    retry();
  };

  // Drag by the title bar, resize by the edges (desktop only; a phone gets a fixed sheet).
  const drag = useRef<{ edge: Edge | "move"; px: number; py: number; r: Rect } | null>(null);
  const start = (edge: Edge | "move") => (e: RPointerEvent<HTMLElement>) => {
    if (phone || geo.max || e.button !== 0) return;
    if (edge === "move" && (e.target as HTMLElement).closest("button, a")) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { edge, px: e.clientX, py: e.clientY, r: geo.rect };
    setBusy(true);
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
    setBusy(false);
    setGeo((g) => { saveState(g.rect, g.max); return g; });
  };
  const toggleMax = () => setGeo((g) => { const n = { ...g, max: !g.max }; saveState(n.rect, n.max); return n; });

  if (!note) return null;
  const name = note.p.split("/").pop() ?? note.p;
  const max = geo.max && !min;
  const box = phone
    ? `inset-x-2 ${max ? "top-2" : ""} bottom-[calc(max(12px,env(safe-area-inset-bottom))+72px)] ${max || min ? "" : "h-[min(70dvh,600px)]"}`
    : max ? "inset-x-2 top-2 bottom-9" : "";
  const style = phone || max ? undefined : { left: geo.rect.x, top: geo.rect.y, width: geo.rect.w, height: min ? undefined : geo.rect.h };
  const resizable = !phone && !max && !min;
  const status = phase === "checking" ? "检查 Obsidian…"
    : phase === "preview" ? "只读预览"
    : !loaded ? "加载 Obsidian 网页版…"
    : result === null ? "正在切到这篇笔记…"
    : result.ok ? "已在 Obsidian 打开" : `没能切到这篇笔记：${result.error || "出错了"}`;

  // In a portal: the page's entrance animation (.rise > *) and main's stacking context stay out of it.
  return createPortal(
    <div ref={panelRef} role="dialog" aria-modal="false" aria-label={`Obsidian · ${name}`} tabIndex={-1} data-obsidian-panel=""
      style={style}
      className={`card fixed z-40 flex flex-col overflow-hidden bg-[#140f2a] shadow-[0_18px_60px_rgb(0_0_0/0.55)] outline-none ${box}`}>
      <div onPointerDown={start("move")} onPointerMove={move} onPointerUp={end} onPointerCancel={end}
        onDoubleClick={(e) => { if (!phone && !(e.target as HTMLElement).closest("button, a")) toggleMax(); }}
        className={`flex shrink-0 items-center gap-2 border-b border-line py-1.5 pr-1.5 pl-3 select-none ${phone || max ? "" : "cursor-move"}`}>
        <span aria-hidden className={`size-2 shrink-0 rounded-full ${phase === "preview" ? "bg-amber" : phase === "frame" && loaded ? "bg-green" : "bg-faint"}`} />
        <span className="label shrink-0 text-violet">obsidian</span>
        <span className="min-w-0 flex-1 truncate text-[12px] text-ink" title={note.p}>{name}</span>
        <button type="button" className="rounded-md px-2 py-1 text-[14px] leading-none text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet"
          aria-label={min ? "还原" : "最小化"} title={min ? "还原" : "最小化"} onClick={() => setMin((m) => !m)}>{min ? "▢" : "—"}</button>
        <button type="button" className="rounded-md px-2 py-1 text-[13px] leading-none text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet"
          aria-label={geo.max ? "还原大小" : "最大化"} title={geo.max ? "还原大小" : "最大化"} onClick={() => { setMin(false); toggleMax(); }}>{geo.max ? "❐" : "□"}</button>
        <button type="button" className="rounded-md p-1.5 text-muted hover:bg-white/5 hover:text-ink focus-visible:outline-2 focus-visible:outline-violet"
          aria-label="关闭" title="关闭（Esc）" onClick={close}><IconClose size={16} /></button>
      </div>

      <div className={`relative min-h-0 flex-1 ${min ? "hidden" : ""}`}>
        {phase === "frame" && (
          <iframe key={frameKey} title={`Obsidian 网页版 · ${name}`} src={WEB} onLoad={() => setLoaded(true)}
            allow="clipboard-read; clipboard-write; fullscreen; autoplay"
            className={`absolute inset-0 size-full border-0 bg-[#0b0817] ${busy ? "pointer-events-none" : ""}`} />
        )}
        {phase === "checking" && <p className="p-4 text-[12px] text-faint">检查 Obsidian…</p>}
        {phase === "preview" && (
          <div className="scroll-thin absolute inset-0 overflow-auto px-4 py-3" role="region" tabIndex={0} aria-label="只读预览">
            {reason && (
              <div role="status" className="mb-3 flex flex-wrap items-center gap-2 rounded-md border border-amber/40 bg-amber/10 px-3 py-2 text-[12px] text-amber">
                <span className="min-w-0 flex-1">没法在这里显示 Obsidian：{reason}。下面是只读预览。</span>
                <button type="button" className="btn shrink-0" onClick={toFrame}>重试</button>
                <a className="btn shrink-0" href={WEB} target="_blank" rel="noopener">在新窗口登录 Obsidian</a>
              </div>
            )}
            {!reason && (
              <p className="mb-3 text-[11px] text-faint">
                画面黑屏可以点“回到 Obsidian”重新连接；要登录的话先 <a className="text-blue underline underline-offset-2" href={WEB} target="_blank" rel="noopener">在新窗口登录 Obsidian</a>，登录后再回来。
              </p>
            )}
            <NotePreview p={note.p} attempt={attempt} />
          </div>
        )}
      </div>

      <div className={`flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-t border-line px-3 py-1.5 text-[11px] ${min ? "hidden" : ""}`}>
        <span role="status" className={`min-w-0 flex-1 truncate max-md:basis-full ${result && !result.ok && phase === "frame" ? "text-amber" : "text-faint"}`}>
          {phase === "frame" && loaded ? <>{status}<span className="max-md:hidden"> · 黑屏就重新加载；要登录就在新窗口打开，登录后重新加载</span></> : status}
        </span>
        {phase === "frame"
          ? <>
              <button type="button" className="btn shrink-0" onClick={retry}>重新加载</button>
              <button type="button" className="btn shrink-0" onClick={toPreview}>只读预览</button>
            </>
          : phase === "preview" && <button type="button" className="btn shrink-0" onClick={toFrame}>{reason ? "重试" : "回到 Obsidian"}</button>}
        <a className="btn shrink-0" href={WEB} target="_blank" rel="noopener">在新窗口打开</a>
        {isMac && <a className="btn shrink-0" href={localLink(note.p)}>用本机 Obsidian 打开</a>}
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
