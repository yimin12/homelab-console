// PDF body of the reader panel: pdf.js (pdfjs-dist, pinned in package.json), loaded only when a PDF opens.
//
// CSP (backend/app.py): everything stays 'self'. The worker is a same-origin build asset (Vite ?url), so
// it is a plain module worker under script-src 'self', never a blob: worker. The CMaps (CJK text), the
// standard fonts and the image decoders are copied next to the build by vite.config.ts (/pdfjs/<version>/)
// and fetched same-origin. The file itself is read through a PDFDataRangeTransport that asks
// /api/files/file for byte ranges with vfetch, so pdf.js never follows a login redirect and an expired
// session shows 「登录已过期 · 重新登录」 like every other reader.
//
// If pdf.js cannot open the file (or the user asks for it), the browser's own viewer shows it in a
// same-origin <iframe> of the raw file (frame-src 'self').
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import type { PDFDocumentLoadingTask, PDFDocumentProxy, PDFPageProxy, RenderTask } from "pdfjs-dist";
import { Expired, fileUrlOf, vfetch } from "../obsidian-vault";
import { Toolbar, toolBtn } from "./bodies";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
const ASSETS = new URL(`/pdfjs/${pdfjs.version}/`, window.location.href).href;
const HEAD = 256 * 1024; // the first request; a smaller file arrives whole
const GAP = 12;

class Transport extends pdfjs.PDFDataRangeTransport {
  url = "";
  fail: (e: unknown) => void = () => {};
  requestDataRange(begin: number, end: number) {
    vfetch(this.url, { headers: { Range: `bytes=${begin}-${end - 1}` } })
      .then(async (r) => {
        if (r.status !== 206 && r.status !== 200) throw new Error(`读取失败（${r.status}）`);
        let b = new Uint8Array(await r.arrayBuffer());
        if (r.status === 200) b = b.subarray(begin, end);
        this.onDataRange(begin, b);
      })
      .catch((e) => this.fail(e));
  }
}

async function openPdf(s: string, p: string, onFail: (e: unknown) => void): Promise<PDFDocumentLoadingTask> {
  const url = fileUrlOf(s, p);
  const r = await vfetch(url, { headers: { Range: `bytes=0-${HEAD - 1}` } });
  if (r.status !== 206 && r.status !== 200) {
    const j = await r.json().catch(() => ({}));
    throw new Error(r.status === 404 ? "这个文件不存在（可能已被移走或删除）" : j.error || `读取失败（${r.status}）`);
  }
  const head = new Uint8Array(await r.arrayBuffer());
  const total = Number((r.headers.get("Content-Range") || "").split("/")[1]);
  const common = {
    cMapUrl: `${ASSETS}cmaps/`, cMapPacked: true, standardFontDataUrl: `${ASSETS}standard_fonts/`,
    wasmUrl: `${ASSETS}wasm/`, iccUrl: `${ASSETS}iccs/`, enableXfa: false,
  };
  if (r.status === 200 || !Number.isFinite(total) || total <= head.length) return pdfjs.getDocument({ ...common, data: head });
  const t = new Transport(total, head);
  t.url = url;
  t.fail = onFail;
  return pdfjs.getDocument({ ...common, range: t, disableAutoFetch: true });
}

type Size = { w: number; h: number }; // at scale 1

function PdfPage({ doc, n, scale, size, root, query, onSize, pageRef }: {
  doc: PDFDocumentProxy; n: number; scale: number; size: Size; root: HTMLElement | null; query: string;
  onSize: (n: number, s: Size) => void; pageRef: (el: HTMLDivElement | null) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const textRef = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  const [drawn, setDrawn] = useState(0); // bumps when the text layer is ready

  useEffect(() => {
    const el = box.current;
    if (!el || !root) return;
    const io = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { root, rootMargin: "1200px 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, [root]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const text = textRef.current;
    if (!near || !canvas || !text) return;
    let task: RenderTask | null = null;
    let layer: pdfjs.TextLayer | null = null;
    let alive = true;
    let page: PDFPageProxy | null = null;
    (async () => {
      page = await doc.getPage(n);
      if (!alive) return;
      const raw = page.getViewport({ scale: 1 });
      if (Math.abs(raw.width - size.w) > 0.5 || Math.abs(raw.height - size.h) > 0.5) onSize(n, { w: raw.width, h: raw.height });
      const vp = page.getViewport({ scale });
      const dpr = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(16e6 / (vp.width * vp.height)));
      canvas.width = Math.floor(vp.width * dpr);
      canvas.height = Math.floor(vp.height * dpr);
      canvas.style.width = `${Math.floor(vp.width)}px`;
      canvas.style.height = `${Math.floor(vp.height)}px`;
      task = page.render({ canvas, viewport: vp, transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined });
      await task.promise;
      if (!alive) return;
      text.replaceChildren();
      text.style.setProperty("--total-scale-factor", String(scale));
      layer = new pdfjs.TextLayer({ textContentSource: page.streamTextContent(), container: text, viewport: vp });
      await layer.render();
      if (alive) setDrawn((d) => d + 1);
    })().catch((e) => {
      if ((e as Error)?.name !== "RenderingCancelledException" && alive) console.warn("pdf page", n, e);
    });
    return () => {
      alive = false;
      task?.cancel();
      layer?.cancel();
    };
  }, [near, doc, n, scale]); // eslint-disable-line react-hooks/exhaustive-deps -- size/onSize only report

  // Far away again: give the canvas memory back.
  useEffect(() => {
    if (near) return;
    const c = canvasRef.current;
    if (c) { c.width = 0; c.height = 0; }
    textRef.current?.replaceChildren();
  }, [near]);

  // Search hits: text-layer spans that contain the query.
  useEffect(() => {
    const t = textRef.current;
    if (!t) return;
    const q = query.toLowerCase();
    for (const span of t.querySelectorAll("span"))
      span.classList.toggle("pdf-hit", !!q && (span.textContent || "").toLowerCase().includes(q));
  }, [query, drawn]);

  const w = Math.floor(size.w * scale);
  const h = Math.floor(size.h * scale);
  return (
    <div ref={(el) => { box.current = el; pageRef(el); }} data-page={n} className="relative mx-auto bg-white shadow-[0_2px_12px_rgb(0_0_0/0.4)]"
      style={{ width: w, height: h, marginBottom: GAP }}>
      <canvas ref={canvasRef} className="absolute top-0 left-0" aria-hidden />
      <div ref={textRef} className="textLayer" />
      {!near && <span className="absolute inset-0 flex items-center justify-center text-[11px] text-black/30">{n}</span>}
    </div>
  );
}

export default function PdfBody({ s, p }: { s: string; p: string }) {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [native, setNative] = useState(false); // the browser's own viewer in an iframe
  const [sizes, setSizes] = useState<Record<number, Size>>({});
  const [zoom, setZoom] = useState<"fit" | number>("fit");
  const [width, setWidth] = useState(0);
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState("1");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState(""); // the searched text
  const [hits, setHits] = useState<number[] | null>(null); // one entry per match: its page
  const [hitAt, setHitAt] = useState(0);
  const [searching, setSearching] = useState(false);
  const [root, setRoot] = useState<HTMLDivElement | null>(null);
  const pages = useRef<(HTMLDivElement | null)[]>([]);
  const texts = useRef<Map<number, string>>(new Map());

  useEffect(() => {
    let alive = true;
    let task: PDFDocumentLoadingTask | null = null;
    setDoc(null);
    setError(null);
    setNative(false);
    texts.current.clear();
    const fail = (e: unknown) => {
      if (!alive) return;
      if (e instanceof Expired) setError("登录已过期");
      else setNative(true); // pdf.js could not: the browser's viewer may
    };
    openPdf(s, p, fail).then(async (t) => {
      task = t;
      if (!alive) { void t.destroy(); return; }
      const x = await t.promise;
      if (!alive) return;
      const first = (await x.getPage(1)).getViewport({ scale: 1 });
      if (!alive) return;
      setSizes({ 0: { w: first.width, h: first.height } });
      setDoc(x);
      setPage(1);
      setPageInput("1");
    }).catch((e) => {
      if (!alive) return;
      if (e instanceof Expired) setError("登录已过期");
      else if (e instanceof Error && /读取失败|不存在|受保护/.test(e.message)) setError(e.message);
      else { console.warn("pdf.js", e); setNative(true); }
    });
    return () => { alive = false; void task?.destroy(); };
  }, [s, p]);

  useEffect(() => {
    if (!root) return;
    const ro = new ResizeObserver(() => setWidth(root.clientWidth));
    ro.observe(root);
    return () => ro.disconnect();
  }, [root]);

  const base = sizes[0] ?? { w: 612, h: 792 };
  const scale = zoom === "fit" ? Math.max(0.1, (width - 2 * GAP - 8) / base.w) : zoom;
  const sizeOf = (n: number) => sizes[n] ?? base;
  const onSize = useCallback((n: number, sz: Size) => setSizes((m) => ({ ...m, [n]: sz })), []);

  // Zoom keeps the reading position.
  const keep = useRef<number | null>(null);
  const setZoomKeep = (z: "fit" | number) => {
    if (root) keep.current = root.scrollTop / Math.max(1, root.scrollHeight);
    setZoom(z);
  };
  useLayoutEffect(() => {
    if (root && keep.current !== null) { root.scrollTop = keep.current * root.scrollHeight; keep.current = null; }
  }, [scale, root]);

  const goTo = useCallback((n: number) => {
    const el = pages.current[n - 1];
    if (root && el) root.scrollTop = el.offsetTop - GAP;
    setPage(n);
    setPageInput(String(n));
  }, [root]);

  const onScroll = () => {
    if (!root || !doc) return;
    const mid = root.scrollTop + root.clientHeight / 3;
    let n = 1;
    for (let i = 0; i < doc.numPages; i++) {
      const el = pages.current[i];
      if (el && el.offsetTop <= mid) n = i + 1; else break;
    }
    if (n !== page) { setPage(n); setPageInput(String(n)); }
  };

  const step = (k: number) => setZoomKeep(Math.min(6, Math.max(0.25, Math.round(scale * k * 100) / 100)));

  const search = async (text: string) => {
    const t = text.trim();
    if (!doc || !t) { setQuery(""); setHits(null); return; }
    if (t === query && hits) { // the same search again: the next match
      if (hits.length) { const i = (hitAt + 1) % hits.length; setHitAt(i); goTo(hits[i]); }
      return;
    }
    setSearching(true);
    const needle = t.toLowerCase();
    const found: number[] = [];
    for (let n = 1; n <= doc.numPages; n++) {
      let str = texts.current.get(n);
      if (str === undefined) {
        const c = await (await doc.getPage(n)).getTextContent();
        str = c.items.map((it) => ("str" in it ? it.str + (it.hasEOL ? "\n" : "") : "")).join("").toLowerCase();
        texts.current.set(n, str);
      }
      for (let i = str.indexOf(needle); i >= 0; i = str.indexOf(needle, i + needle.length)) found.push(n);
    }
    setSearching(false);
    setQuery(t);
    setHits(found);
    const i = Math.max(0, found.findIndex((n) => n >= page));
    setHitAt(i);
    if (found.length) goTo(found[i]);
  };
  const prevHit = () => { if (hits?.length) { const i = (hitAt - 1 + hits.length) % hits.length; setHitAt(i); goTo(hits[i]); } };

  if (error) return <div className="p-4 text-[12px] text-amber">{error}</div>;
  if (native) {
    return (
      <div className="flex h-full flex-col">
        <Toolbar>
          <span className="mr-auto">浏览器内置阅读器</span>
          {doc && <button type="button" className={toolBtn()} onClick={() => setNative(false)}>返回 pdf.js</button>}
        </Toolbar>
        <iframe title={p.split("/").pop()} src={fileUrlOf(s, p)} data-pdf-native="" className="min-h-0 w-full flex-1 bg-white" />
      </div>
    );
  }
  const n = doc?.numPages ?? 0;
  return (
    <div className="flex h-full flex-col" data-pdf="">
      <Toolbar>
        <button type="button" className={toolBtn()} aria-label="上一页" disabled={page <= 1} onClick={() => goTo(page - 1)}>‹</button>
        <form className="flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); const v = Math.min(n, Math.max(1, Number(pageInput) || 1)); goTo(v); }}>
          <input value={pageInput} onChange={(e) => setPageInput(e.target.value)} aria-label="页码" inputMode="numeric" data-page-input=""
            className="num w-10 rounded border border-line bg-transparent px-1 text-center text-ink outline-none focus:border-violet/60" />
          <span className="num" data-pages="">/ {n || "…"}</span>
        </form>
        <button type="button" className={toolBtn()} aria-label="下一页" disabled={page >= n} onClick={() => goTo(page + 1)}>›</button>
        <span className="mx-1 h-4 w-px bg-line" />
        <button type="button" className={toolBtn()} aria-label="缩小" onClick={() => step(1 / 1.2)}>−</button>
        <span className="num w-11 text-center" data-zoom="">{Math.round(scale * 100)}%</span>
        <button type="button" className={toolBtn()} aria-label="放大" onClick={() => step(1.2)}>+</button>
        <button type="button" className={toolBtn(zoom === "fit")} aria-pressed={zoom === "fit"} onClick={() => setZoomKeep("fit")}>适合宽度</button>
        <form className="ml-auto flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); void search(q); }}>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜索" aria-label="在 PDF 里搜索" data-pdf-search=""
            className="w-28 rounded border border-line bg-transparent px-1.5 text-ink outline-none focus:border-violet/60" />
          <span className="num min-w-10 text-center" data-hits="">{searching ? "…" : hits ? (hits.length ? `${hitAt + 1}/${hits.length}` : "0") : ""}</span>
          {hits && hits.length > 0 && <button type="button" className={toolBtn()} aria-label="上一个" onClick={prevHit}>↑</button>}
          {hits && hits.length > 0 && <button type="button" className={toolBtn()} aria-label="下一个" onClick={() => void search(q)}>↓</button>}
        </form>
        <button type="button" className={toolBtn()} title="用浏览器内置的 PDF 阅读器" onClick={() => setNative(true)}>内置</button>
      </Toolbar>
      <div ref={setRoot} onScroll={onScroll} className="scroll-thin min-h-0 flex-1 overflow-auto bg-[#2a2540] pt-3" role="region" tabIndex={0} aria-label="PDF" data-preview="">
        {!doc ? <p className="p-4 text-[12px] text-faint">读取中…</p>
          : width > 0 && Array.from({ length: n }, (_, i) => (
            <PdfPage key={i} doc={doc} n={i + 1} scale={scale} size={sizeOf(i + 1)} root={root} query={query} onSize={onSize}
              pageRef={(el) => { pages.current[i] = el; }} />
          ))}
      </div>
    </div>
  );
}
