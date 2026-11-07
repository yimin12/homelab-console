// 文件: one place for every storage (homelab develop.md 23.1). Left: the storages (TrueNAS datasets,
// app volumes, each machine's home and data directories). Right: two panes side by side (one on
// phones). Phase 2 is read-only: browse, preview, download. Dragging between panes to copy or move
// comes in phase 3. Data: /api/files/* (backend/filehub.py through the dashboard backend).
import { useCallback, useEffect, useMemo, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AnimatePresence, motion } from "motion/react";
import { IconClose } from "../components/icons";
import { spring } from "../lib/motion";
import type { FileEntry, FileStorage } from "../lib/types";
import { bytes } from "../widgets/infra/kit";

const api = (path: string, q: Record<string, string>) => `/api/files${path}?${new URLSearchParams(q)}`;
const fileUrl = (s: string, p: string, dl = false) => api("/file", { s, p, ...(dl ? { dl: "1" } : {}) });
const join = (a: string, b: string) => (a ? `${a}/${b}` : b);
const date = (t: number) => (t ? new Date(t * 1000).toLocaleString("zh-CN", { year: "2-digit", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "");
const ext = (n: string) => n.toLowerCase().split(".").pop() ?? "";
const KIND = (n: string): "image" | "video" | "audio" | "pdf" | "text" | null => {
  const e = ext(n);
  if (["jpg", "jpeg", "png", "gif", "webp", "avif", "bmp", "svg", "heic"].includes(e)) return "image";
  if (["mp4", "webm", "mov", "m4v", "mkv"].includes(e)) return "video";
  if (["mp3", "m4a", "flac", "wav", "ogg", "aac"].includes(e)) return "audio";
  if (e === "pdf") return "pdf";
  if (["txt", "md", "json", "yaml", "yml", "toml", "csv", "log", "py", "ts", "tsx", "js", "sh", "go", "rs", "html", "css", "xml", "ini", "conf", "srt", "tex", "bib"].includes(e)) return "text";
  return null;
};

type PaneState = { storage: string | null; path: string; entries: FileEntry[] | null; error: string | null; hidden: boolean };
const empty: PaneState = { storage: null, path: "", entries: null, error: null, hidden: false };

function usePane(initial: string | null) {
  const [st, setSt] = useState<PaneState>({ ...empty, storage: initial });
  const load = useCallback((storage: string, path: string, hidden: boolean) => {
    setSt((x) => ({ ...x, storage, path, hidden, entries: null, error: null }));
    fetch(api("/list", { s: storage, p: path, ...(hidden ? { hidden: "1" } : {}) }))
      .then((r) => r.json())
      .then((j) => setSt((x) => (x.storage === storage && x.path === path ? { ...x, entries: j.ok ? j.entries : null, error: j.ok ? null : j.error || "读取失败" } : x)))
      .catch(() => setSt((x) => (x.storage === storage && x.path === path ? { ...x, error: "读取失败" } : x)));
  }, []);
  useEffect(() => { if (initial) load(initial, "", false); }, [initial, load]);
  return { st, open: (s: string, p = "") => load(s, p, st.hidden), toggleHidden: () => st.storage && load(st.storage, st.path, !st.hidden) };
}

function Crumbs({ label, path, onGo }: { label: string; path: string; onGo: (p: string) => void }) {
  const parts = path ? path.split("/") : [];
  return (
    <div className="scroll-thin flex min-w-0 items-center gap-1 overflow-x-auto text-[12px] whitespace-nowrap">
      <button type="button" className="text-violet hover:underline" onClick={() => onGo("")}>{label}</button>
      {parts.map((p, i) => (
        <span key={i} className="flex items-center gap-1">
          <span className="text-faint">/</span>
          <button type="button" className={i === parts.length - 1 ? "text-ink" : "text-muted hover:underline"} onClick={() => onGo(parts.slice(0, i + 1).join("/"))}>{p}</button>
        </span>
      ))}
    </div>
  );
}

function Pane({ pane, storages, active, onFocus, onPreview }: {
  pane: ReturnType<typeof usePane>; storages: FileStorage[]; active: boolean; onFocus: () => void;
  onPreview: (s: string, p: string) => void;
}) {
  const { st, open, toggleHidden } = pane;
  const s = storages.find((x) => x.id === st.storage);
  return (
    <section onMouseDown={onFocus} className={`card flex min-h-[460px] min-w-0 flex-col gap-2 p-4 transition-shadow ${active ? "ring-1 ring-violet/50" : ""}`}>
      {!s ? (
        <div className="flex flex-1 items-center justify-center text-[12px] text-faint">从左边选一个存储</div>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <Crumbs label={s.label} path={st.path} onGo={(p) => open(s.id, p)} />
            <button type="button" onClick={toggleHidden} className={`chip ml-auto shrink-0 ${st.hidden ? "text-ink" : "text-faint"}`} title="显示以点开头的文件（凭据文件始终隐藏）">.隐藏</button>
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)_80px_120px] gap-2 border-b border-white/[0.06] pb-1 text-[10.5px] text-faint">
            <span>名称</span><span className="text-right">大小</span><span className="hidden text-right sm:block">修改时间</span>
          </div>
          <div className="scroll-thin -mx-1 flex max-h-[62vh] flex-col overflow-y-auto">
            {st.path && (
              <button type="button" className="rounded px-1 py-1 text-left text-[12.5px] text-muted hover:bg-white/[0.04]"
                onClick={() => open(s.id, st.path.split("/").slice(0, -1).join("/"))}>↩ 上一级</button>
            )}
            {st.error ? <div className="p-3 text-[12px] text-red">{st.error}</div>
              : !st.entries ? Array.from({ length: 6 }, (_, i) => <div key={i} className="m-1 h-5 animate-pulse rounded bg-white/[0.04]" />)
              : st.entries.length === 0 ? <div className="p-3 text-[12px] text-faint">空文件夹</div>
              : st.entries.map((e) => (
                <button key={e.name} type="button" title={e.name}
                  onClick={() => (e.dir ? open(s.id, join(st.path, e.name)) : onPreview(s.id, join(st.path, e.name)))}
                  className="grid grid-cols-[minmax(0,1fr)_80px_120px] items-center gap-2 rounded px-1 py-1 text-left text-[12.5px] hover:bg-white/[0.04]">
                  <span className={`truncate ${e.dir ? "text-ink" : "text-muted"}`}>{e.dir ? "📁 " : ""}{e.name}</span>
                  <span className="num text-right text-[11px] text-faint">{e.dir ? "" : bytes(e.size, 1)}</span>
                  <span className="num hidden text-right text-[11px] text-faint sm:block">{date(e.mtime)}</span>
                </button>
              ))}
          </div>
        </>
      )}
    </section>
  );
}

function Preview({ target, onClose }: { target: { s: string; p: string } | null; onClose: () => void }) {
  const [text, setText] = useState<string | null>(null);
  const name = target?.p.split("/").pop() ?? "";
  const kind = target ? KIND(name) : null;
  useEffect(() => {
    setText(null);
    if (!target || kind !== "text") return;
    let alive = true;
    // Only the first 256 KB of a text file.
    fetch(fileUrl(target.s, target.p), { headers: { Range: "bytes=0-262143" } }).then((r) => (r.ok ? r.text() : "读取失败"))
      .then((t) => alive && setText(t)).catch(() => alive && setText("读取失败"));
    return () => { alive = false; };
  }, [target, kind]);
  return (
    <Dialog.Root open={Boolean(target)} onOpenChange={(o) => !o && onClose()}>
      <AnimatePresence>
        {target && (
          <Dialog.Portal forceMount>
            <Dialog.Overlay asChild forceMount>
              <motion.div className="fixed inset-0 z-40 bg-[#05030c]/85" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }} />
            </Dialog.Overlay>
            <div className="pointer-events-none fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-8">
              <Dialog.Content asChild forceMount aria-describedby={undefined}>
                <motion.div initial={{ opacity: 0, y: 24, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1, transition: spring.snappy }}
                  exit={{ opacity: 0, y: 12, transition: { duration: 0.14 } }}
                  className="card pointer-events-auto flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden bg-[#140f2a]">
                  <div className="flex items-center gap-3 px-5 pt-4 pb-2">
                    <Dialog.Title className="label min-w-0 truncate">{name}</Dialog.Title>
                    <a className="chip ml-auto shrink-0" href={fileUrl(target.s, target.p, true)} download>下载</a>
                    <Dialog.Close className="rounded-md p-2 text-muted hover:bg-white/5 hover:text-ink"><IconClose size={18} /></Dialog.Close>
                  </div>
                  <div className="scroll-thin flex min-h-[240px] items-center justify-center overflow-auto px-5 pb-5">
                    {kind === "image" ? <img src={fileUrl(target.s, target.p)} alt={name} className="max-h-[78vh] max-w-full rounded-lg object-contain" />
                      : kind === "video" ? <video src={fileUrl(target.s, target.p)} controls className="max-h-[78vh] max-w-full rounded-lg" />
                      : kind === "audio" ? <audio src={fileUrl(target.s, target.p)} controls className="w-full" />
                      : kind === "pdf" ? <iframe title={name} src={fileUrl(target.s, target.p)} className="h-[78vh] w-full rounded-lg bg-white" />
                      : kind === "text" ? <pre className="num w-full self-start text-[12px] leading-relaxed whitespace-pre-wrap text-muted">{text ?? "读取中…"}</pre>
                      : <p className="text-[12px] text-faint">这种文件不能预览，可以下载。</p>}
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

export default function Files() {
  const [storages, setStorages] = useState<FileStorage[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const [preview, setPreview] = useState<{ s: string; p: string } | null>(null);
  useEffect(() => {
    let alive = true;
    const load = () => fetch("/api/files/storages").then((r) => r.json())
      .then((j) => { if (alive) { if (j.ok) { setStorages(j.storages); setErr(null); } else setErr(j.error || "读取失败"); } })
      .catch(() => alive && setErr("filehub 不可用"));
    load();
    const t = setInterval(load, 60000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  const panes = [usePane("nas-media"), usePane(null)];
  const groups = useMemo(() => {
    const m = new Map<string, FileStorage[]>();
    for (const s of storages ?? []) m.set(s.group, [...(m.get(s.group) ?? []), s]);
    return [...m.entries()];
  }, [storages]);
  if (err && !storages) return <div className="card mt-2 flex min-h-[140px] items-center justify-center p-5"><span className="num text-[12px] text-faint">$ {err}</span></div>;
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[220px_minmax(0,1fr)]">
      <aside className="card flex min-w-0 flex-col gap-3 p-4">
        <span className="chip self-start">storage // {storages?.length ?? "…"}</span>
        <div className="flex max-h-[30vh] flex-col gap-3 overflow-y-auto lg:max-h-none">
          {!storages ? <div className="h-40 animate-pulse rounded bg-white/[0.03]" /> : groups.map(([g, list]) => (
            <div key={g} className="flex flex-col gap-0.5">
              <div className="text-[10.5px] tracking-wide text-faint uppercase">{g}</div>
              {list.map((s) => (
                <button key={s.id} type="button" onClick={() => panes[active].open(s.id)} disabled={s.online === false}
                  className={`flex items-center gap-2 rounded px-2 py-1 text-left text-[12.5px] hover:bg-white/[0.05] disabled:cursor-not-allowed disabled:opacity-40 ${panes[active].st.storage === s.id ? "bg-white/[0.06] text-ink" : "text-muted"}`}>
                  <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${s.online === false ? "bg-faint" : s.online ? "bg-green" : "bg-amber"}`} />
                  <span className="min-w-0 truncate">{s.label}</span>
                  {s.kind === "app" && <span className="num ml-auto shrink-0 text-[9.5px] text-faint">只读</span>}
                  {s.total ? <span className="num ml-auto shrink-0 text-[10px] text-faint">{bytes(s.free ?? 0, 0)}</span> : null}
                </button>
              ))}
            </div>
          ))}
        </div>
      </aside>
      <div className="flex min-w-0 flex-col gap-3">
        <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
          {panes.map((p, i) => (
            <div key={i} className={i === 1 ? "hidden xl:block" : ""}>
              <Pane pane={p} storages={storages ?? []} active={active === i} onFocus={() => setActive(i)} onPreview={(s, path) => setPreview({ s, p: path })} />
            </div>
          ))}
        </div>
        <div className="card flex items-center gap-3 px-4 py-2.5 text-[11.5px] text-faint">
          <span className="chip">jobs // 0</span>
          现在是只读阶段：可以浏览、预览、下载。在两栏之间拖动复制、移动和上传将在下一阶段开放。凭据文件（.ssh、.env、密钥等）始终隐藏。
        </div>
      </div>
      <Preview target={preview} onClose={() => setPreview(null)} />
    </div>
  );
}
