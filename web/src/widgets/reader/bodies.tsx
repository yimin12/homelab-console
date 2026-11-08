// The reader panel's simple bodies: source text with highlighting, CSV/TSV as a table, an image with fit
// and zoom. The PDF body is pdf-body.tsx (loaded on demand with pdf.js); video is ../video-preview.tsx.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Tok } from "./highlight";

const HIGHLIGHT_MAX = 400 * 1024; // larger text is shown plain: thousands of spans would make scrolling slow

export const toolBtn = (on = false) =>
  `rounded px-2 py-0.5 text-[11px] focus-visible:outline-2 focus-visible:outline-violet ${on ? "bg-white/10 text-ink" : "text-muted hover:bg-white/5 hover:text-ink"}`;

export function Toolbar({ children }: { children: ReactNode }) {
  return <div className="flex shrink-0 flex-wrap items-center gap-1 border-b border-line px-2 py-1 text-[11px] text-faint">{children}</div>;
}

// ---------------------------------------------------------------- source text

export function CodeView({ text, lang, wrap }: { text: string; lang: string; wrap: boolean }) {
  const [toks, setToks] = useState<Tok[] | null>(null);
  useEffect(() => {
    setToks(null);
    if (lang === "plain" || text.length > HIGHLIGHT_MAX) return;
    let alive = true;
    import("./highlight").then((m) => { if (alive) setToks(m.tokenize(text, lang)); }, () => { /* plain text stays */ });
    return () => { alive = false; };
  }, [text, lang]);
  return (
    <pre data-code="" data-lang={lang} data-highlighted={toks ? "" : undefined}
      className={`num m-0 min-h-full px-4 py-3 text-[12px] leading-relaxed text-muted ${wrap ? "break-words whitespace-pre-wrap" : "w-max min-w-full whitespace-pre"}`}>
      {toks ? toks.map(([c, t], i) => (c ? <span key={i} className={c}>{t}</span> : t)) : text}
    </pre>
  );
}

export function TextBody({ text, lang }: { text: string; lang: string }) {
  const [wrap, setWrap] = useState(lang === "log" || lang === "plain" || lang === "md");
  return (
    <div className="flex h-full flex-col">
      <Toolbar>
        <span className="num mr-auto">{lang === "plain" ? "text" : lang}</span>
        <button type="button" className={toolBtn(wrap)} aria-pressed={wrap} onClick={() => setWrap((w) => !w)}>自动换行</button>
      </Toolbar>
      <div className="scroll-thin min-h-0 flex-1 overflow-auto" role="region" tabIndex={0} aria-label="内容" data-preview="">
        <CodeView text={text} lang={lang} wrap={wrap} />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- CSV / TSV

const ROWS_MAX = 2000;

// RFC 4180: quoted fields may hold the separator, "" and newlines.
export function parseCsv(text: string, sep: string, limit: number): { rows: string[][]; more: boolean } {
  const rows: string[][] = [];
  let row: string[] = [];
  let f = "";
  let q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += c;
    } else if (c === '"' && f === "") q = true;
    else if (c === sep) { row.push(f); f = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(f); f = "";
      rows.push(row); row = [];
      if (rows.length > limit) return { rows: rows.slice(0, limit), more: true };
    } else f += c;
  }
  if (f !== "" || row.length) { row.push(f); rows.push(row); }
  return { rows, more: false };
}

export function CsvBody({ text, tsv, cut }: { text: string; tsv: boolean; cut: boolean }) {
  const [raw, setRaw] = useState(false);
  const sep = useMemo(() => {
    if (tsv) return "\t";
    const nl = text.indexOf("\n");
    const first = text.slice(0, nl > 0 ? nl : 4096);
    return (first.match(/;/g)?.length ?? 0) > (first.match(/,/g)?.length ?? 0) ? ";" : ",";
  }, [text, tsv]);
  const { rows, more } = useMemo(() => {
    // A cut file ends mid-row: drop that row.
    const t = cut ? text.slice(0, Math.max(0, text.lastIndexOf("\n"))) : text;
    return raw ? { rows: [], more: false } : parseCsv(t, sep, ROWS_MAX);
  }, [text, sep, cut, raw]);
  const width = rows.reduce((n, r) => Math.max(n, r.length), 0);
  return (
    <div className="flex h-full flex-col">
      <Toolbar>
        <span className="mr-auto">{raw ? "原文" : `${rows.length}${more ? "+" : ""} 行 × ${width} 列${more ? `（只显示前 ${ROWS_MAX} 行）` : ""}`}</span>
        <button type="button" className={toolBtn(!raw)} aria-pressed={!raw} onClick={() => setRaw(false)}>表格</button>
        <button type="button" className={toolBtn(raw)} aria-pressed={raw} onClick={() => setRaw(true)}>原文</button>
      </Toolbar>
      <div className="scroll-thin min-h-0 flex-1 overflow-auto" role="region" tabIndex={0} aria-label="内容" data-preview="">
        {raw ? <CodeView text={text} lang="plain" wrap={false} /> : (
          <table data-csv="" className="num border-separate border-spacing-0 text-[11.5px] text-muted">
            <thead className="sticky top-0 bg-[#1a1435]">
              <tr>
                <th className="border-r border-b border-line px-2 py-1 text-right font-normal text-faint">#</th>
                {(rows[0] ?? []).concat(Array(Math.max(0, width - (rows[0]?.length ?? 0))).fill("")).map((c, i) => (
                  <th key={i} className="border-r border-b border-line px-2 py-1 text-left font-semibold whitespace-nowrap text-ink">{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(1).map((r, i) => (
                <tr key={i} className="hover:bg-white/[0.03]">
                  <td className="border-r border-b border-line/50 px-2 py-0.5 text-right text-faint">{i + 1}</td>
                  {Array.from({ length: width }, (_, j) => (
                    <td key={j} className="max-w-[28rem] truncate border-r border-b border-line/50 px-2 py-0.5 whitespace-nowrap" title={r[j]}>{r[j] ?? ""}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- image

export function ImageBody({ src, name }: { src: string; name: string }) {
  const [zoom, setZoom] = useState<"fit" | number>("fit");
  const [nat, setNat] = useState<{ w: number; h: number } | null>(null);
  const [broken, setBroken] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const fitScale = () => {
    const b = box.current;
    if (!b || !nat) return 1;
    return Math.min(1, (b.clientWidth - 16) / nat.w, (b.clientHeight - 16) / nat.h);
  };
  const step = (k: number) => setZoom((z) => Math.min(8, Math.max(0.1, Math.round((z === "fit" ? fitScale() : z) * k * 100) / 100)));
  return (
    <div className="flex h-full flex-col">
      <Toolbar>
        <span className="num mr-auto">{nat ? `${nat.w} × ${nat.h}` : ""}</span>
        <button type="button" className={toolBtn()} aria-label="缩小" onClick={() => step(1 / 1.25)}>−</button>
        <span className="num w-12 text-center" data-zoom="">{zoom === "fit" ? "适应" : `${Math.round(zoom * 100)}%`}</span>
        <button type="button" className={toolBtn()} aria-label="放大" onClick={() => step(1.25)}>+</button>
        <button type="button" className={toolBtn(zoom === "fit")} aria-pressed={zoom === "fit"} onClick={() => setZoom("fit")}>适应</button>
        <button type="button" className={toolBtn(zoom === 1)} aria-pressed={zoom === 1} onClick={() => setZoom(1)}>100%</button>
      </Toolbar>
      <div ref={box} className={`scroll-thin min-h-0 flex-1 overflow-auto bg-[#0b0817] p-2 ${zoom === "fit" ? "flex items-center justify-center" : ""}`}
        role="region" tabIndex={0} aria-label="图片" data-preview="">
        {broken ? <p className="p-4 text-[12px] text-amber">图片读取失败（浏览器可能不支持这种格式，可以下载后查看）</p> : (
          <img src={src} alt={name} data-image="" onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} onError={() => setBroken(true)}
            style={zoom === "fit" || !nat ? undefined : { width: nat.w * zoom, maxWidth: "none" }}
            className={zoom === "fit" ? "max-h-full max-w-full object-contain" : "m-auto block"} />
        )}
      </div>
    </div>
  );
}
