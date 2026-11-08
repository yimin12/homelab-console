// A small, safe Markdown renderer for Obsidian notes (the 文件 page's reader panel, reader/panel.tsx: Obsidian notes and other .md files).
// It builds React elements only: no innerHTML, raw HTML in a note shows as text, and external links
// open only for http(s). It covers what notes in the vault use: front matter, headings, lists and tasks,
// quotes and Obsidian callouts, code, tables, rules, emphasis, ==highlights==, [[wikilinks]], embeds,
// images, #tags. A .canvas file shows its cards in reading order.
//
// Links into the vault are the caller's: with an MdCtx, [[target|alias]], [text](relative/path.md),
// ![[file]] and ![alt](relative/path.png) are handed to it (it resolves them and renders a button or an
// image); without one they show as plain text. External images are not loaded (the page's CSP allows
// only its own origin), they show as a link.
import type { ReactNode } from "react";

export type MdCtx = {
  /** [[target|alias]] (wiki: true) or [label](target) with a vault path (wiki: false, target URL-decoded). */
  link: (target: string, label: ReactNode, wiki: boolean, key: number) => ReactNode;
  /** ![[target|size]] (wiki: true) or ![alt](target) with a vault path (wiki: false, target URL-decoded). */
  embed: (target: string, alt: string, width: number | null, wiki: boolean, key: number) => ReactNode;
};

type Block =
  | { t: "front"; text: string }
  | { t: "h"; level: number; text: string }
  | { t: "code"; lang: string; text: string }
  | { t: "hr" }
  | { t: "quote"; callout: string | null; title: string; body: Block[] }
  | { t: "table"; head: string[]; rows: string[][] }
  | { t: "list"; ordered: boolean; start: number; items: { task: null | boolean; body: Block[] }[] }
  | { t: "p"; text: string };

const FENCE = /^\s{0,3}(`{3,}|~{3,})\s*([^`\s]*)/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const HR = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const QUOTE = /^\s{0,3}>/;
const ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const TABLE_RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const indent = (s: string) => s.match(/^\s*/)![0].replace(/\t/g, "    ").length;
const cells = (s: string) => s.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map((c) => c.trim()); // \| inside a cell ([[a\|b]]) is not a column
const startsBlock = (l: string, next?: string) =>
  FENCE.test(l) || HEADING.test(l) || HR.test(l) || QUOTE.test(l) || ITEM.test(l) || (l.includes("|") && next !== undefined && TABLE_RULE.test(next));

function blocks(lines: string[], depth = 0): Block[] {
  const out: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    const fence = l.match(FENCE);
    if (fence) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !(lines[i].trim().startsWith(fence[1][0].repeat(fence[1].length)) && !lines[i].trim().slice(fence[1].length).trim())) body.push(lines[i++]);
      i++;
      out.push({ t: "code", lang: fence[2], text: body.join("\n") });
      continue;
    }
    const h = l.match(HEADING);
    if (h) { out.push({ t: "h", level: h[1].length, text: h[2] }); i++; continue; }
    if (HR.test(l)) { out.push({ t: "hr" }); i++; continue; }
    if (QUOTE.test(l)) {
      const body: string[] = [];
      while (i < lines.length && QUOTE.test(lines[i])) body.push(lines[i++].replace(/^\s{0,3}> ?/, ""));
      const c = body[0]?.match(/^\[!([\w-]+)\][+-]?\s*(.*)$/);
      if (c) body.shift();
      out.push({ t: "quote", callout: c ? c[1].toLowerCase() : null, title: c ? c[2] || c[1] : "", body: depth < 8 ? blocks(body, depth + 1) : [{ t: "p", text: body.join("\n") }] });
      continue;
    }
    if (l.includes("|") && i + 1 < lines.length && TABLE_RULE.test(lines[i + 1])) {
      const head = cells(l);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(cells(lines[i++]));
      out.push({ t: "table", head, rows });
      continue;
    }
    const m = l.match(ITEM);
    if (m) {
      const base = indent(l);
      const ordered = /\d/.test(m[2]);
      const items: { task: null | boolean; body: Block[] }[] = [];
      while (i < lines.length) {
        const im = lines[i].match(ITEM);
        if (!im || indent(lines[i]) !== base || /\d/.test(im[2]) !== ordered) break;
        let first = im[3];
        let task: null | boolean = null;
        const t = first.match(/^\[([ xX])\]\s+(.*)$/);
        if (t) { task = t[1] !== " "; first = t[2]; }
        const body = [first];
        i++;
        // The item's own lines: more indented ones (nested lists, continuations) and lazy
        // continuations of its paragraph; a blank line ends it unless indented content follows.
        while (i < lines.length) {
          const n = lines[i];
          if (!n.trim()) {
            if (i + 1 < lines.length && lines[i + 1].trim() && indent(lines[i + 1]) > base) { body.push(""); i++; continue; }
            break;
          }
          if (indent(n) > base) { body.push(n.replace(/^\s+/, (s) => s.slice(Math.min(s.length, base + 2)))); i++; continue; }
          if (!startsBlock(n, lines[i + 1]) && body[body.length - 1] !== "") { body.push(n); i++; continue; }
          break;
        }
        items.push({ task, body: depth < 8 ? blocks(body, depth + 1) : [{ t: "p", text: body.join("\n") }] });
        while (i < lines.length && !lines[i].trim() && i + 1 < lines.length && (lines[i + 1].match(ITEM) && indent(lines[i + 1]) === base)) i++;
      }
      out.push({ t: "list", ordered, start: ordered ? parseInt(m[2], 10) : 1, items });
      continue;
    }
    const para = [l];
    i++;
    while (i < lines.length && lines[i].trim() && !startsBlock(lines[i], lines[i + 1])) para.push(lines[i++]);
    out.push({ t: "p", text: para.join("\n") });
  }
  return out;
}

const INLINE = new RegExp([
  /(`+)([^`\n]|[^`\n][^\n]*?[^`\n])\1(?!`)/.source,                // 1,2 code
  /!\[\[([^\]\n]+)\]\]/.source,                                       // 3 embed
  /\[\[([^\]\n]+)\]\]/.source,                                        // 4 wikilink
  /!\[([^\]\n]*)\]\(([^)\s]+)(?:\s+"[^"\n]*")?\)/.source,             // 5,6 image
  /\[([^\]\n]+)\]\(([^)\s]+)(?:\s+"[^"\n]*")?\)/.source,              // 7,8 link
  /\*\*([^*\n](?:[^\n]*?[^*\s])?)\*\*/.source,                        // 9 bold
  /__([^_\n](?:[^\n]*?[^_\s])?)__/.source,                            // 10 bold
  /~~([^~\n]+)~~/.source,                                             // 11 strike
  /==([^=\n]+)==/.source,                                             // 12 highlight
  /\*([^*\s](?:[^*\n]*[^*\s])?)\*/.source,                            // 13 em
  /(?<![\p{L}\p{N}])_([^_\s](?:[^_\n]*[^_\s])?)_(?![\p{L}\p{N}])/u.source, // 14 em
  /(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/.source,                  // 15 bare url
  /(?<![\p{L}\p{N}_/#&])#([\p{L}\p{N}_/-]*[\p{L}_][\p{L}\p{N}_/-]*)/u.source, // 16 tag
].join("|"), "gu");

const safeHref = (u: string) => (/^https?:\/\//i.test(u) ? u : null);
// A link target that is a path in the vault: not a URL of any scheme, not a bare #fragment.
const vaultPath = (u: string) => {
  if (/^[a-z][a-z0-9+.-]*:/i.test(u) || u.startsWith("#") || u.startsWith("//")) return null;
  try { return decodeURIComponent(u); } catch { return u; }
};
const size = (s: string | undefined) => (s && /^\d{1,4}(x\d{1,4})?$/.test(s) ? parseInt(s, 10) : null);
const ext = (href: string, label: ReactNode, key: number) => (
  <a key={key} href={href} target="_blank" rel="noopener noreferrer" className="text-blue underline decoration-blue/40 underline-offset-2 hover:decoration-blue">{label}</a>
);

function inline(text: string, ctx?: MdCtx, depth = 0): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let k = 0;
  const re = new RegExp(INLINE.source, INLINE.flags);
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    last = m.index + m[0].length;
    const nest = (s: string) => (depth < 6 ? inline(s, ctx, depth + 1) : s);
    if (m[2] !== undefined) out.push(<code key={k++} className="rounded bg-white/5 px-1 py-px text-[0.92em] text-pink">{m[2]}</code>);
    else if (m[3] !== undefined) {
      const [target, opt] = m[3].replace(/\\\|/g, "|").split("|");
      const w = size(opt?.trim());
      out.push(ctx ? ctx.embed(target.trim(), w || opt === undefined ? target.trim() : opt.trim(), w, true, k++) : <span key={k++} className="text-faint">〔嵌入 {target}〕</span>);
    } else if (m[4] !== undefined) {
      const [target, alias] = m[4].replace(/\\\|/g, "|").split("|");
      const label = alias?.trim() || target.trim();
      out.push(ctx ? ctx.link(target.trim(), label, true, k++) : <span key={k++} className="text-violet" title={target}>{label}</span>);
    } else if (m[6] !== undefined) {
      const [alt, opt] = m[5].split("|");
      const href = safeHref(m[6]);
      const path = href ? null : vaultPath(m[6]);
      out.push(href ? ext(href, `〔图片 ${alt || m[6]}〕`, k++)
        : ctx && path ? ctx.embed(path, alt, size(opt?.trim()), false, k++)
        : <span key={k++} className="text-faint">〔图片 {alt || m[6]}〕</span>);
    } else if (m[8] !== undefined) {
      const href = safeHref(m[8]);
      const path = href ? null : vaultPath(m[8]);
      out.push(href ? ext(href, nest(m[7]), k++) : ctx && path ? ctx.link(path, nest(m[7]), false, k++) : <span key={k++}>{nest(m[7])}</span>);
    } else if (m[9] !== undefined || m[10] !== undefined) out.push(<strong key={k++} className="font-semibold text-ink">{nest(m[9] ?? m[10])}</strong>);
    else if (m[11] !== undefined) out.push(<del key={k++} className="text-faint">{nest(m[11])}</del>);
    else if (m[12] !== undefined) out.push(<mark key={k++} className="rounded bg-amber/25 px-0.5 text-ink">{nest(m[12])}</mark>);
    else if (m[13] !== undefined || m[14] !== undefined) out.push(<em key={k++}>{nest(m[13] ?? m[14])}</em>);
    else if (m[15] !== undefined) out.push(ext(m[15], m[15], k++));
    else if (m[16] !== undefined) out.push(<span key={k++} className="text-purple">#{m[16]}</span>);
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const CALLOUT: Record<string, string> = { warning: "border-amber", caution: "border-amber", attention: "border-amber", danger: "border-red",
  error: "border-red", bug: "border-red", failure: "border-red", success: "border-green", check: "border-green", done: "border-green",
  tip: "border-cyan", hint: "border-cyan", important: "border-cyan", question: "border-amber", help: "border-amber", faq: "border-amber" };
const HSIZE = ["", "text-[19px]", "text-[17px]", "text-[15px]", "text-[14px]", "text-[13px]", "text-[13px]"];

function render(bs: Block[], ctx?: MdCtx): ReactNode[] {
  return bs.map((b, i) => {
    switch (b.t) {
      case "front": return <pre key={i} className="num mb-3 overflow-x-auto rounded-md border border-line bg-white/[0.03] px-3 py-2 text-[11px] text-faint">{b.text}</pre>;
      case "h": {
        const H = `h${b.level}` as "h1";
        return <H key={i} className={`mt-4 mb-2 font-semibold text-ink first:mt-0 ${HSIZE[b.level]}`}>{inline(b.text, ctx)}</H>;
      }
      case "code": return <pre key={i} className="num my-2 overflow-x-auto rounded-md bg-[#0b0817] px-3 py-2 text-[12px] leading-relaxed text-muted">{b.text}</pre>;
      case "hr": return <hr key={i} className="my-4 border-line" />;
      case "quote": return b.callout
        ? <div key={i} className={`my-2 rounded-md border-l-2 bg-white/[0.03] px-3 py-2 ${CALLOUT[b.callout] ?? "border-violet"}`}>
            <p className="mb-1 font-semibold text-ink">{inline(b.title, ctx)}</p>{render(b.body, ctx)}
          </div>
        : <blockquote key={i} className="my-2 border-l-2 border-line pl-3 text-muted">{render(b.body, ctx)}</blockquote>;
      case "table": return (
        <div key={i} className="my-2 overflow-x-auto">
          <table className="border-collapse text-[12px]">
            <thead><tr>{b.head.map((c, j) => <th key={j} className="border border-line px-2 py-1 text-left font-semibold text-ink">{inline(c, ctx)}</th>)}</tr></thead>
            <tbody>{b.rows.map((r, j) => <tr key={j}>{r.map((c, n) => <td key={n} className="border border-line px-2 py-1 align-top">{inline(c, ctx)}</td>)}</tr>)}</tbody>
          </table>
        </div>
      );
      case "list": {
        const L = b.ordered ? "ol" : "ul";
        return (
          <L key={i} start={b.ordered && b.start !== 1 ? b.start : undefined} className={`my-1.5 pl-5 ${b.ordered ? "list-decimal" : "list-disc"}`}>
            {b.items.map((it, j) => (
              <li key={j} className={`my-0.5 ${it.task !== null ? "list-none -ml-5" : ""}`}>
                {it.task !== null && <input type="checkbox" checked={it.task} readOnly disabled className="mr-2 align-[-2px] accent-violet" aria-label={it.task ? "已完成" : "未完成"} />}
                {it.body[0]?.t === "p" ? <><span className={it.task ? "text-faint line-through" : ""}>{inline(it.body[0].text, ctx)}</span>{render(it.body.slice(1), ctx)}</> : render(it.body, ctx)}
              </li>
            ))}
          </L>
        );
      }
      default: return <p key={i} className="my-2 whitespace-pre-line">{inline(b.text, ctx)}</p>;
    }
  });
}

export function parseMarkdown(text: string): Block[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  if (lines[0]?.trim() === "---") {
    const end = lines.findIndex((l, i) => i > 0 && i < 200 && (l.trim() === "---" || l.trim() === "..."));
    if (end > 0) return [{ t: "front", text: lines.slice(1, end).join("\n") }, ...blocks(lines.slice(end + 1))];
  }
  return blocks(lines);
}

export function Markdown({ text, ctx }: { text: string; ctx?: MdCtx }) {
  return <div className="text-[13px] leading-relaxed break-words text-muted">{render(parseMarkdown(text), ctx)}</div>;
}

type CanvasNode = { type?: string; text?: string; file?: string; url?: string; label?: string; x?: number; y?: number };

// A canvas is JSON (nodes with positions); the preview lists its cards top to bottom, left to right.
export function CanvasPreview({ text, ctx }: { text: string; ctx?: MdCtx }) {
  let nodes: CanvasNode[] | null = null;
  try {
    const j = JSON.parse(text);
    if (Array.isArray(j?.nodes)) nodes = j.nodes.filter((n: unknown) => n && typeof n === "object");
  } catch { /* shown as text below */ }
  if (!nodes) return <pre className="num text-[12px] whitespace-pre-wrap text-muted">{text}</pre>;
  const sorted = [...nodes].sort((a, b) => (Number(a.y) || 0) - (Number(b.y) || 0) || (Number(a.x) || 0) - (Number(b.x) || 0));
  return (
    <div className="flex flex-col gap-2">
      {sorted.length === 0 && <p className="text-[12px] text-faint">这个白板是空的。</p>}
      {sorted.map((n, i) => (
        <div key={i} className="inner rounded-md px-3 py-2">
          {n.type === "text" && typeof n.text === "string" ? <Markdown text={n.text} ctx={ctx} />
            : n.type === "file" && typeof n.file === "string" ? <p className="text-[12px] text-violet">📄 {ctx ? ctx.link("/" + n.file, n.file, true, 0) : n.file}</p>
            : n.type === "link" && typeof n.url === "string" ? <p className="text-[12px]">{safeHref(n.url) ? ext(n.url, n.url, 0) : n.url}</p>
            : n.type === "group" ? <p className="label">分组 · {typeof n.label === "string" ? n.label : ""}</p>
            : <p className="text-[12px] text-faint">（{String(n.type ?? "未知")} 卡片）</p>}
        </div>
      ))}
    </div>
  );
}
