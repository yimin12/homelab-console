// 文件 page, phase 4 (homelab develop.md 23.1): filename search across every storage, and space
// analysis of a folder. Data: GET /api/files/search and /api/files/space (backend/filehub_index.py,
// a nightly index kept current by filehub's own writes). Mounted by pages/Files.tsx.
import { useEffect, useRef, useState } from "react";
import { bytes, Treemap } from "./infra/kit";

export type Hit = { storage: string; path: string; dir: boolean; size: number; mtime: number };
type SpaceItem = { name: string; path: string; dir: boolean; bytes: number; files: number };
type Space = { storage: string; path: string; bytes: number | null; files: number | null; items: SpaceItem[];
  largest: { path: string; bytes: number; mtime: number }[]; indexed: number | null; partial: boolean; error: string | null };

const when = (t: number | null) => (t ? new Date(t * 1000).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "从未");

/** Search box with results; onOpen(storage, folder, name) shows the hit in the focused pane. */
export function FileSearch({ labels, onOpen }: { labels: Record<string, string>; onOpen: (storage: string, folder: string, name: string) => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) { setHits(null); return; }
    const n = ++seq.current;
    const t = window.setTimeout(() => {
      setBusy(true);
      fetch(`/api/files/search?${new URLSearchParams({ q: term })}`).then((r) => r.json())
        .then((j) => { if (n === seq.current) setHits(j.ok ? j.hits : []); })
        .catch(() => { if (n === seq.current) setHits([]); })
        .finally(() => { if (n === seq.current) setBusy(false); });
    }, 250);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="card flex flex-col gap-2 px-4 py-3">
      <div className="flex items-center gap-2">
        <span className="chip shrink-0">find</span>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="在所有存储里按文件名搜索（每晚建索引，自己的改动即时更新）"
          aria-label="按文件名搜索" className="min-w-0 flex-1 rounded bg-transparent text-[13px] text-ink outline-none placeholder:text-faint focus-visible:ring-2 focus-visible:ring-violet/60" />
        {busy && <span className="num text-[11px] text-faint">…</span>}
        {q && <button type="button" className="text-[11px] text-faint hover:text-ink" onClick={() => setQ("")}>清除</button>}
      </div>
      {hits && (
        <div className="scroll-thin flex max-h-[34vh] flex-col overflow-y-auto border-t border-white/[0.06] pt-1">
          {hits.length === 0 ? <div className="p-2 text-[12px] text-faint">没有找到</div> : hits.map((h) => {
            const slash = h.path.lastIndexOf("/");
            const folder = slash < 0 ? "" : h.path.slice(0, slash);
            const name = h.path.slice(slash + 1);
            return (
              <button key={h.storage + h.path} type="button" onClick={() => onOpen(h.storage, h.dir ? h.path : folder, h.dir ? "" : name)}
                className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_70px] items-center gap-3 rounded px-1 py-1 text-left text-[12px] hover:bg-white/[0.04]">
                <span className={`truncate ${h.dir ? "text-ink" : "text-muted"}`}>{h.dir ? "📁 " : ""}{name}</span>
                <span className="truncate text-[11px] text-faint">{labels[h.storage] ?? h.storage} / {folder}</span>
                <span className="num text-right text-[11px] text-faint">{h.dir ? "" : bytes(h.size, 1)}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** Space analysis of one folder: treemap of its children, the largest files below it, drill-down. */
export function SpacePanel({ storage, path, label, onGo }: { storage: string; path: string; label: string; onGo: (path: string) => void }) {
  const [d, setD] = useState<Space | null | "error">(null);
  useEffect(() => {
    let alive = true;
    setD(null);
    fetch(`/api/files/space?${new URLSearchParams({ s: storage, p: path })}`).then((r) => r.json())
      .then((j) => alive && setD(j.ok ? j.space : "error")).catch(() => alive && setD("error"));
    return () => { alive = false; };
  }, [storage, path]);
  if (d === "error") return <p className="text-[12px] text-red">读取失败</p>;
  if (!d) return <div className="h-48 animate-pulse rounded-xl bg-white/[0.03]" />;
  if (d.bytes == null && /^\.(claude|codex)(\/|$)/.test(path)) return <p className="text-[12px] text-faint">.claude、.codex 里的 skill 目录不进索引，空间分析看不到这里</p>;
  if (d.bytes == null) return <p className="text-[12px] text-faint">这个存储还没有索引（每晚建一次）{d.error ? `：上次失败 ${d.error}` : ""}</p>;
  return (
    <div className="flex flex-col gap-4">
      <div className="num flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[12px] text-muted">
        <span className="text-[18px] text-violet">{bytes(d.bytes, 1)}</span>
        <span>{(d.files ?? 0).toLocaleString()} 个文件</span>
        <span className="text-faint">{label}{path ? ` / ${path}` : ""} · 索引于 {when(d.indexed)}{d.partial ? " · 部分（文件太多）" : ""}</span>
      </div>
      {d.items.length > 0 && <Treemap items={d.items.map((i) => ({ name: i.name, value: i.bytes }))} height={200} format={(v) => bytes(v, 1)} />}
      <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
        <div className="flex flex-col gap-1">
          <div className="label">这一层</div>
          {d.items.map((i) => (
            <button key={i.path} type="button" disabled={!i.dir} onClick={() => onGo(i.path)}
              className="grid grid-cols-[minmax(0,1fr)_72px_46px] items-center gap-2 rounded px-1 py-0.5 text-left text-[12px] enabled:hover:bg-white/[0.04]">
              <span className={`truncate ${i.dir ? "text-ink" : "text-muted"}`}>{i.dir ? "📁 " : ""}{i.name}</span>
              <span className="num text-right text-faint">{bytes(i.bytes, 1)}</span>
              <span className="num text-right text-[10.5px] text-faint">{d.bytes ? `${((i.bytes / d.bytes) * 100).toFixed(0)}%` : ""}</span>
            </button>
          ))}
        </div>
        <div className="flex flex-col gap-1">
          <div className="label">最大的文件</div>
          {d.largest.map((f) => (
            <div key={f.path} className="grid grid-cols-[minmax(0,1fr)_72px] gap-2 text-[12px]" title={f.path}>
              <span className="truncate text-muted">{f.path.slice(path ? path.length + 1 : 0)}</span>
              <span className="num text-right text-faint">{bytes(f.bytes, 1)}</span>
            </div>
          ))}
        </div>
      </div>
      {path && <button type="button" className="btn self-start" onClick={() => onGo(path.split("/").slice(0, -1).join("/"))}>↩ 上一级</button>}
    </div>
  );
}
