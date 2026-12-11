// Agent context index (homelab develop.md 30, context-api in namespace context): every host's subagents,
// skills, CLAUDE.md / AGENTS.md, memories and the homelab-agents system prompts, with what each one costs
// in tokens. "Resident" is what Claude Code loads into every session without being asked (CLAUDE.md,
// MEMORY.md, skill and agent descriptions); it is what makes sessions heavy, so the list is ranked by it.
//
// The files on the hosts are the master copy. Saving or deleting here queues an op; the host's ctxsync
// daemon applies it within a minute (old version backed up to ~/.claude/context-backups), or reports a
// conflict when the file changed there in the meantime. Admins only (the backend checks too).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Card } from "../../components/Card";
import { Segmented } from "../../components/Segmented";
import { FILES_OPEN, navigate } from "../../lib/router";
import { ago, tok } from "./format";
import { HOST_ORDER, hostCmp, organize } from "./contextList";

type Kind = "instructions" | "memory_index" | "memory" | "skill" | "agent" | "prompt" | "tools";
type PendingOp = { id: number; action: "update" | "delete" } | null;
type Item = {
  id: number; host: string; path: string; real_path?: string | null; kind: Kind; name: string; description: string; scope: string;
  sha: string | null; bytes: number | null; tokens: number; resident_tokens: number; status: "ok" | "blocked";
  readonly: boolean; mtime: number | null; indexed_at: number; pending_op?: PendingOp; score?: number; snippet?: string;
};
type Op = { id: number; action: string; state: string; result: string; actor: string; created: number; done_at: number | null };
type Detail = Item & { content: string | null; ops: Op[] };
type HostStats = { items: number; tokens: number; resident_global: number; by_kind: Record<string, number>;
  resident_by_scope: Record<string, number>; last_seen?: number };

const KIND_LABEL: Record<Kind, string> = {
  instructions: "指令", memory_index: "记忆索引", memory: "记忆", skill: "skill", agent: "agent", prompt: "prompt", tools: "工具",
};
// Group headings of the list (contextList.KIND_ORDER is their order).
const GROUP_LABEL: Record<Kind, string> = { ...KIND_LABEL, prompt: "集群 prompt" };
const KIND_TONE: Record<Kind, string> = {
  instructions: "text-amber", memory_index: "text-pink", memory: "text-purple", skill: "text-cyan", agent: "text-green", prompt: "text-blue", tools: "text-muted",
};
type Filter = "all" | "agent" | "skill" | "instructions" | "memory" | "prompt";
const FILTERS: { value: Filter; label: string; kinds: Kind[] }[] = [
  { value: "all", label: "全部", kinds: [] },
  { value: "agent", label: "Agent", kinds: ["agent"] },
  { value: "skill", label: "Skill", kinds: ["skill"] },
  { value: "instructions", label: "指令", kinds: ["instructions"] },
  { value: "memory", label: "记忆", kinds: ["memory", "memory_index"] },
  { value: "prompt", label: "集群 prompt", kinds: ["prompt"] },
];
// Each host's home folder in the 文件 page (filehub storages). There, a .claude or .codex folder at any depth
// stays blocked except the skill folders at the home's top (backend/filehub.py SKILL_DIRS, read-only), and a
// path through a link is never followed: so the link goes to where the file really lives (real_path), and
// not for paths that rule refuses. filehub's other name rules (credential words, ":" or "~1" in a name) are
// not repeated here: such a rare link opens on the page's own 403. Never for an item withheld as
// credential-like (status blocked): the file page would show what the index kept on the host.
const HOME_STORAGE: Record<string, string> = { mbp: "mbp-home", orca01: "orca01-home", orca02: "orca02-home" };
const SKILL_HOME = /^~\/(\.claude\/skills|\.codex\/skills|\.claude\/plugins\/cache\/[^/]+\/[^/]+\/[^/]+\/skills|\.claude\/plugins\/synced\/[^/]+\/[^/]+\/skills)\//;
// Where filehub treats a folder as a skill's (read-only, docs/code/media only): a skill whose link leads
// anywhere else (a repo of its own) gets no button, since there its state files would show and it would be
// writable.
// Since 2026-12-10 most links lead into ~/agent-skills/skills or ~/.cache/agent-skills/vendor (filehub SKILL_DIRS).
const SKILL_RULES = /^~\/(\.claude\/skills|\.codex\/skills|\.claude\/plugins\/(cache\/[^/]+\/[^/]+\/[^/]+|synced\/[^/]+\/[^/]+)\/skills|claude-config\/skills|(.+\/)?\.agents\/skills|(.+\/)?agent-skills\/(skills|vendor))\//i;
function filesLink(it: Item): string | null {
  // Skills only: their folders are read-only in the files page. AGENTS.md, CLAUDE.md or a memory opened there
  // could be saved without the admin mode the 上下文 editor asks for (code-review 2026-12-09).
  if (it.kind !== "skill") return null;
  const storage = HOME_STORAGE[it.host];
  const path = it.real_path || it.path;
  if (!storage || it.status !== "ok" || !path.startsWith("~/")) return null;
  if (path.split("/").some((c) => /^\.(claude|codex)$/i.test(c)) && !SKILL_HOME.test(path)) return null;
  if (!SKILL_RULES.test(path)) return null;
  const parts = path.slice(2).split("/");
  const q = new URLSearchParams({ s: storage, p: parts.slice(0, -1).join("/"), f: parts[parts.length - 1] });
  return `/files?${q}`;
}
// A file that really lives in the agent-skills checkout or its vendor cache (ctxdb model.repo_managed): the
// nodes' pulls reset edits made there, so it is changed in the repo (homelab-agents marks it read-only).
const repoManaged = (it: { path: string; real_path?: string | null }) => [it.real_path, it.path].some((p) => p != null && /^~\/(agent-skills|\.cache\/agent-skills)\//.test(p));
const readonlyWhy = (it: Item) => (it.kind === "tools" ? "在 ~/agent-skills 里改"
  : repoManaged(it) ? "由 agent-skills 仓库管理：在笔记本的 ~/agent-skills 里改，commit 并 push"
  : it.kind === "prompt" ? "改动请走 git" : "插件自带：在插件里改，插件更新会覆盖");
const OP_STATE: Record<string, string> = { pending: "等待主机", done: "已完成", conflict: "冲突", failed: "失败", cancelled: "已撤销" };

const post = (url: string, body: unknown) =>
  fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" }, body: JSON.stringify(body) });

async function json<T>(r: Response): Promise<T> {
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((d as { error?: string }).error || `HTTP ${r.status}`);
  return d as T;
}

function KindTag({ kind }: { kind: Kind }) {
  return <span className={`num shrink-0 rounded-full border border-line px-1.5 py-px text-[10.5px] ${KIND_TONE[kind]}`}>{KIND_LABEL[kind]}</span>;
}

function HostBars({ stats }: { stats: Record<string, HostStats> }) {
  const hosts = Object.keys(stats).sort((a, b) => (HOST_ORDER.indexOf(a) + 99) % 99 - (HOST_ORDER.indexOf(b) + 99) % 99 || a.localeCompare(b));
  const max = Math.max(1, ...hosts.map((h) => stats[h].resident_global));
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
      {hosts.map((h) => {
        const s = stats[h];
        const stale = s.last_seen && Date.now() / 1000 - s.last_seen > 600;
        return (
          <div key={h} className="inner flex min-w-0 flex-col gap-1.5 px-3.5 py-2.5"
            title={Object.entries(s.resident_by_scope).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([k, v]) => `${k}: ${v}`).join("\n")}>
            <div className="flex items-baseline gap-2">
              <span className="text-[13px] text-ink">{h}</span>
              <span className="num text-[11px] text-faint">{s.items} 项 · 共 ≈{tok(s.tokens)}</span>
              <span className={`num ml-auto text-[10.5px] ${stale ? "text-amber" : "text-faint"}`}>{s.last_seen ? ago(s.last_seen) : "未同步"}</span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
              <div className="h-full rounded-full bg-violet" style={{ width: `${(s.resident_global / max) * 100}%` }} />
            </div>
            <div className="num text-[11px] text-muted">全局常驻 ≈{tok(s.resident_global)} tokens / 会话</div>
          </div>
        );
      })}
    </div>
  );
}

function HostChip({ host }: { host: string }) {
  return <span className="num rounded-full bg-white/[0.06] px-1.5 py-px text-[10.5px] text-muted">{host}</span>;
}

function Row({ it, hosts, active, onPick }: { it: Item; hosts: string[]; active: boolean; onPick: () => void }) {
  return (
    <button type="button" onClick={onPick}
      className={`grid w-full grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12.5px] transition-colors ${active ? "bg-white/[0.08]" : "hover:bg-white/[0.04]"}`}>
      <KindTag kind={it.kind} />
      <span className="min-w-0 truncate">
        <span className="inline-flex max-w-full items-center gap-1.5 align-middle">
          <span className="truncate text-ink">{it.name}</span>
          {hosts.map((h) => <HostChip key={h} host={h} />)}
          {it.scope !== "global" && <span className="truncate text-faint">· {it.scope}</span>}
        </span>
        {it.snippet && <span className="block truncate text-[11px] text-faint">{it.snippet.split("\n").slice(1).join(" ").slice(0, 160)}</span>}
      </span>
      <span className="num flex shrink-0 items-center gap-1.5 text-[11px]">
        {it.status === "blocked" && <span className="text-red" title="看起来含有凭据，内容没有上传">已拦截</span>}
        {it.readonly && <span className="text-faint" title={readonlyWhy(it)}>只读</span>}
        {it.pending_op && <span className="text-amber">{it.pending_op.action === "delete" ? "待删除" : "待写入"}</span>}
        {it.score !== undefined && <span className="text-cyan">{it.score.toFixed(2)}</span>}
        {it.resident_tokens > 0 && <span className="text-violet" title="每个会话自动加载的部分">常驻 {tok(it.resident_tokens)}</span>}
        <span className="text-faint">≈{tok(it.tokens)}</span>
      </span>
    </button>
  );
}

function Editor({ id, onChanged }: { id: number; onChanged: () => void }) {
  const [d, setD] = useState<Detail | null>(null);
  const [gone, setGone] = useState(false);
  const [text, setText] = useState("");
  // The version the text in the box is based on (sha + its text). It changes only when the box is
  // (re)filled from the host's content, never by a background refresh: saving sends this sha, so an edit
  // made on an older version than what the host now has is refused as a conflict instead of overwriting.
  const [base, setBase] = useState<{ sha: string | null; text: string }>({ sha: null, text: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDel, setConfirmDel] = useState(false);
  // After an op finishes, the host re-indexes on its next loop: keep looking until the sha moves (or the
  // item is gone), so the box does not show the old text as if the save had been lost.
  const [awaitSha, setAwaitSha] = useState<string | null>(null);
  const dirty = text !== base.text;
  const live = useRef({ text, base });
  live.current = { text, base };

  const fill = (x: Detail) => { setText(x.content ?? ""); setBase({ sha: x.sha, text: x.content ?? "" }); };
  const load = useCallback(async (refresh = false) => {
    try {
      const r = await fetch(`/api/context/items/${id}`);
      if (r.status === 404) { setGone(true); return; }
      const x = await json<Detail>(r);
      const { text: cur, base: b } = live.current;
      // A refresh refills the box only when it holds no unsaved change, or already holds exactly the
      // host's new content (our own save, now re-indexed).
      if (!refresh || cur === b.text || cur === (x.content ?? "")) fill(x);
      setD(x);
      setErr("");
    } catch (e) {
      setErr((e as Error).message);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);
  const pending = d?.ops.find((o) => o.state === "pending");
  const waiting = Boolean(pending) || (awaitSha !== null && d?.sha === awaitSha && !gone);
  useEffect(() => {
    if (!waiting) return;
    // Every 4 s for three minutes, then every 30 s (a host may be offline for hours).
    let t = setInterval(() => load(true), 4000);
    const slow = setTimeout(() => { clearInterval(t); t = setInterval(() => load(true), 30_000); setAwaitSha(null); }, 180_000);
    return () => { clearInterval(t); clearTimeout(slow); };
  }, [waiting, load]);
  useEffect(() => { if (d && !waiting) onChanged(); }, [waiting]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (gone) onChanged(); }, [gone]); // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (body: { action: "update" | "delete"; content?: string }) => {
    if (!d) return;
    setBusy(true);
    try {
      await json(await post(`/api/context/items/${d.id}/ops`, { ...body, base_sha: base.sha }));
      setConfirmDel(false);
      setAwaitSha(d.sha);
      await load(true);
      onChanged();
    } catch (e) {
      setErr((e as Error).message);
      load(true);  // e.g. 409: the host has a newer version; show it (and "load new version")
    } finally {
      setBusy(false);
    }
  };
  const cancel = async (opId: number) => {
    setBusy(true);
    try {
      await json(await post(`/api/context/ops/${opId}/cancel`, {}));
      setAwaitSha(null);
      await load(true);
      onChanged();
    } catch (e) {
      setErr((e as Error).message);
      load(true);
    } finally {
      setBusy(false);
    }
  };

  if (gone) return <div className="num p-4 text-[12px] text-faint">这一项已经不在索引里了（已删除，或主机上的文件不在了）</div>;
  if (!d) return <div className="num p-4 text-[12px] text-faint">{err ? `$ ${err}` : "加载中…"}</div>;
  const stale = base.sha !== null && d.sha !== base.sha;  // the host has a newer version than the box
  const editable = !d.readonly && d.status === "ok" && !pending;
  const lastOp = d.ops[0];
  const link = filesLink(d);
  return (
    <div className="flex min-w-0 flex-col gap-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <KindTag kind={d.kind} />
        <span className="text-[14px] text-ink">{d.name}</span>
        <span className="num text-[11px] text-faint">≈{tok(d.tokens)} tokens{d.resident_tokens ? ` · 常驻 ${tok(d.resident_tokens)}` : ""}</span>
      </div>
      <div className="num flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-faint">
        <span className="min-w-0 break-all">{d.host}:{d.path}{d.real_path ? ` → ${d.real_path}` : ""}{d.mtime ? ` · 改于 ${ago(d.mtime)}` : ""}</span>
        {link && dirty && <span className="ml-auto shrink-0 rounded-full border border-line px-2.5 py-0.5 text-faint" title="有未保存的修改：先保存或还原">在文件中打开</span>}
        {link && !dirty && (
          // A plain link (new tab, copy address) that stays in the app on an ordinary click.
          <a href={link} onClick={(e) => {
            if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
            e.preventDefault();
            try { sessionStorage.setItem(FILES_OPEN, link); } catch { /* storage off: the folder still opens */ }
            navigate(link);
          }}
            className="ml-auto shrink-0 rounded-full border border-line px-2.5 py-0.5 text-muted hover:text-ink">在文件中打开</a>
        )}
      </div>
      {d.description && <div className="text-[12px] text-muted">{d.description}</div>}
      {d.status === "blocked" ? (
        <div className="inner p-3 text-[12px] text-red">这个文件看起来含有凭据，内容没有离开主机。请在 {d.host} 上直接编辑。</div>
      ) : (
        <textarea value={text} onChange={(e) => setText(e.target.value)} readOnly={!editable} spellCheck={false}
          aria-label={`${d.name} 内容`}
          className="num scroll-thin min-h-[320px] w-full resize-y rounded-xl border border-line bg-black/30 p-3 text-[12px] leading-relaxed text-ink outline-none focus:border-violet/60" />
      )}
      {stale && !pending && (
        <div className="flex flex-wrap items-center gap-2 text-[12px] text-amber">
          {d.host} 上已有新版本，框里的文字基于旧版本，不能直接保存。
          <button type="button" onClick={() => fill(d)} className="rounded-full border border-line px-3 py-1 text-muted hover:text-ink">载入新版本（放弃框里的改动）</button>
        </div>
      )}
      {err && <div className="num text-[12px] text-red">$ {err}</div>}
      {pending ? (
        <div className="flex items-center gap-2 text-[12px] text-amber">
          <span className="live-ping inline-flex h-2 w-2 rounded-full bg-amber" />
          {pending.action === "delete" ? "删除" : "写入"}已排队，等 {d.host} 的 ctxsync 执行（通常 1 分钟内）
          <button type="button" disabled={busy} onClick={() => cancel(pending.id)} className="ml-auto rounded-full border border-line px-3 py-1 text-muted hover:text-ink">撤销</button>
        </div>
      ) : waiting && lastOp?.state === "done" ? (
        <div className="text-[12px] text-green">{d.host} 已执行，等它下一轮把新内容重新编入索引…</div>
      ) : d.readonly && d.kind === "tools" ? (
        <div className="text-[12px] text-faint">工具清单只读：在 ~/agent-skills 里改，ctxsync 下一轮自动更新这里。</div>
      ) : d.readonly ? (
        <div className="text-[12px] text-faint">{d.kind === "prompt" ? "集群 prompt 只读：在 homelab-agents 仓库里改，CI 部署后自动更新这里。"
          : repoManaged(d) ? "由 agent-skills 仓库管理，这里只读：在笔记本的 ~/agent-skills 里改，commit 并 push；各节点 15 分钟内拉取，在别处改会被下次拉取重置。"
          : "插件自带的 skill 只读：插件更新会覆盖这里的改动，要改请在插件里改。"}</div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" disabled={!dirty || stale || busy} onClick={() => act({ action: "update", content: text })}
            className="rounded-full bg-violet/80 px-4 py-1.5 text-[12.5px] text-white disabled:opacity-40">保存到 {d.host}</button>
          {dirty && <button type="button" onClick={() => fill(d)} className="rounded-full border border-line px-3 py-1.5 text-[12.5px] text-muted hover:text-ink">还原</button>}
          <span className="ml-auto" />
          {confirmDel ? (
            <>
              <span className="text-[12px] text-red">{d.kind === "skill" ? "整个 skill 目录" : "文件"}会移到 ~/.claude/context-backups（30 天）</span>
              <button type="button" disabled={busy} onClick={() => act({ action: "delete" })} className="rounded-full bg-red/80 px-3 py-1.5 text-[12.5px] text-white">确认删除</button>
              <button type="button" onClick={() => setConfirmDel(false)} className="rounded-full border border-line px-3 py-1.5 text-[12.5px] text-muted">取消</button>
            </>
          ) : (
            <button type="button" disabled={busy || stale} onClick={() => setConfirmDel(true)} className="rounded-full border border-red/40 px-3 py-1.5 text-[12.5px] text-red hover:bg-red/10">删除</button>
          )}
        </div>
      )}
      {d.ops.length > 0 && (
        <div className="flex flex-col gap-1 border-t border-white/[0.06] pt-2">
          {d.ops.slice(0, 5).map((o) => (
            <div key={o.id} className="num grid grid-cols-[auto_auto_minmax(0,1fr)_auto] gap-2 text-[11px] text-faint">
              <span>{o.action === "delete" ? "删除" : "写入"}</span>
              <span className={o.state === "done" ? "text-green" : o.state === "pending" ? "text-amber" : o.state === "cancelled" ? "" : "text-red"}>{OP_STATE[o.state] || o.state}</span>
              <span className="truncate" title={o.result}>{o.result}</span>
              <span>{o.actor} · {ago(o.created)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// 问 skill: context-api's advisor (local qwen3.5, Claude Haiku only as the fallback) says which tool and skill
// fit a need. Everything the model wrote is rendered as plain text (React escapes it; no HTML, no markdown).
type Pick = { tool: string | null; skill: string | null; skill_id: number | null; how: string; fit: "high" | "medium" | "low" };
type Answer = { model: string; ms: number; summary: string; picks: Pick[]; gaps: string; fallback_reason?: string };
type Candidate = { kind: "skill" | "tool"; name: string; description: string; item_id: number | null; score: number };
const FIT: Record<Pick["fit"], { label: string; tone: string }> = {
  high: { label: "很合适", tone: "text-green" }, medium: { label: "部分合适", tone: "text-amber" }, low: { label: "勉强", tone: "text-faint" },
};

function modelLine(a: Answer) {
  const secs = `${(a.ms / 1000).toFixed(1)}s`;
  if (a.model.startsWith("claude-haiku")) return `Haiku（本地模型不可用：${a.fallback_reason || "?"}） · ${secs}`;
  return `${a.model} 本地 · ${secs}`;
}

function SkillAdvisor({ onOpen }: { onOpen: (id: number) => void }) {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [ans, setAns] = useState<Answer | null>(null);
  const [fail, setFail] = useState<{ error: string; candidates: Candidate[] } | null>(null);
  const submit = async () => {
    const question = q.trim();
    if (!question || busy) return;
    setBusy(true);
    setAns(null);
    setFail(null);
    try {
      const r = await post("/api/context/ask", { question });
      const d = await r.json().catch(() => ({}));
      if (r.ok) setAns(d as Answer);
      else setFail({ error: (d as { error?: string }).error || `HTTP ${r.status}`, candidates: (d as { candidates?: Candidate[] }).candidates || [] });
    } catch (e) {
      setFail({ error: (e as Error).message, candidates: [] });
    } finally {
      setBusy(false);
    }
  };
  const chip = "num rounded-full border border-line px-2 py-px text-[11px]";
  return (
    <div className="inner flex min-w-0 flex-col gap-2 p-3">
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <span className="text-[12.5px] text-muted">问 skill</span>
        <input value={q} onChange={(e) => setQ(e.target.value)} maxLength={2000} disabled={busy}
          placeholder="想做什么？例如：把 B 站课程转成中文笔记" aria-label="问 skill：描述你想做的事"
          className="min-w-[220px] flex-1 rounded-full border border-line bg-white/[0.03] px-4 py-1.5 text-[13px] text-ink outline-none placeholder:text-faint focus:border-violet/60" />
        <button type="submit" disabled={busy || !q.trim()}
          className="rounded-full bg-violet/80 px-4 py-1.5 text-[12.5px] text-white disabled:opacity-40">{busy ? "思考中…" : "提问"}</button>
      </form>
      {busy && <div className="num flex items-center gap-2 text-[12px] text-faint"><span className="live-ping inline-flex h-2 w-2 rounded-full bg-violet" />本地模型在看 skill 和工具清单…</div>}
      {fail && (
        <div className="flex flex-col gap-1.5">
          <div className="num text-[12px] text-red">$ {fail.error}</div>
          {fail.candidates.length > 0 && <div className="text-[12px] text-muted">语义搜索最接近的：</div>}
          {fail.candidates.map((c) => (
            <div key={`${c.kind}:${c.name}`} className="flex min-w-0 items-center gap-2 text-[12px]">
              {c.kind === "skill" && c.item_id ? (
                <button type="button" onClick={() => onOpen(c.item_id!)} className={`${chip} text-cyan hover:bg-white/[0.06]`}>{c.name}</button>
              ) : <span className={`${chip} text-muted`}>{c.kind === "tool" ? "工具 " : ""}{c.name}</span>}
              <span className="truncate text-faint">{c.description}</span>
            </div>
          ))}
        </div>
      )}
      {ans && (
        <div className="flex flex-col gap-2">
          <div className="whitespace-pre-wrap text-[13px] text-ink">{ans.summary}</div>
          {ans.picks.map((p, i) => (
            <div key={i} className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-2 border-t border-white/[0.06] pt-2 text-[12.5px]">
              <span className="flex flex-wrap items-center gap-1">
                {p.tool && <span className={`${chip} text-muted`} title="工具">{p.tool}</span>}
                {p.skill && (p.skill_id ? (
                  <button type="button" onClick={() => onOpen(p.skill_id!)} title="打开这个 skill"
                    className={`${chip} text-cyan hover:bg-white/[0.06]`}>{p.skill}</button>
                ) : <span className={`${chip} text-cyan`}>{p.skill}</span>)}
              </span>
              <span className="whitespace-pre-wrap text-muted">{p.how}</span>
              <span className={`num text-[11px] ${FIT[p.fit]?.tone || "text-faint"}`}>{FIT[p.fit]?.label || p.fit}</span>
            </div>
          ))}
          {ans.gaps && <div className="whitespace-pre-wrap text-[12px] text-amber">还缺：{ans.gaps}</div>}
          <div className="num text-[11px] text-faint">{modelLine(ans)}</div>
        </div>
      )}
    </div>
  );
}

export function ContextCard({ onForbidden }: { onForbidden?: () => void }) {
  const [items, setItems] = useState<Item[] | null>(null);
  const [stats, setStats] = useState<Record<string, HostStats>>({});
  const [err, setErr] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [host, setHost] = useState("all");
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Item[] | null>(null);
  const [pick, setPick] = useState<number | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [searchErr, setSearchErr] = useState("");
  const forbiddenCb = useRef(onForbidden);
  forbiddenCb.current = onForbidden;

  const reload = useCallback(async () => {
    try {
      const [a, b] = await Promise.all([
        fetch("/api/context/items").then((r) => {
          if (r.status === 403) { setForbidden(true); forbiddenCb.current?.(); }
          return json<{ items: Item[] }>(r);
        }),
        fetch("/api/context/stats").then((r) => json<{ hosts: Record<string, HostStats> }>(r)),
      ]);
      setItems(a.items);
      setStats(b.hosts);
      setErr("");
    } catch (e) {
      setErr((e as Error).message);
    }
  }, []);
  useEffect(() => {
    if (forbidden) return;
    reload();
    const t = setInterval(reload, 60_000);
    return () => clearInterval(t);
  }, [reload, forbidden]);

  // Semantic search (context-api, multilingual embeddings), debounced.
  useEffect(() => {
    const term = q.trim();
    setSearchErr("");
    if (term.length < 2) { setHits(null); return; }
    const ctl = new AbortController();
    const t = setTimeout(() => {
      const kinds = FILTERS.find((f) => f.value === filter)!.kinds;
      const p = new URLSearchParams({ q: term, k: "30" });
      if (kinds.length === 1) p.set("kind", kinds[0]);
      if (host !== "all") p.set("host", host);
      fetch(`/api/context/search?${p}`, { signal: ctl.signal }).then((r) => json<{ hits: Item[] }>(r))
        .then((d) => setHits(d.hits)).catch((e) => { if (e.name !== "AbortError") { setHits(null); setSearchErr(e.message); } });
    }, 300);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [q, filter, host]);

  const hosts = useMemo(() => [...new Set((items || []).map((i) => i.host))].sort(hostCmp), [items]);
  const kinds = FILTERS.find((f) => f.value === filter)!.kinds;
  const keep = (i: Item) => (!kinds.length || kinds.includes(i.kind)) && (host === "all" || i.host === host);
  // Search hits stay in score order; the list is grouped by kind, and in 全部主机 identical copies are one row.
  const groups = useMemo(() => hits ? null : organize((items || []).filter(keep), host === "all"),
    [hits, items, filter, host]); // eslint-disable-line react-hooks/exhaustive-deps
  const hitRows = hits ? hits.filter(keep) : [];
  const empty = hits ? !hitRows.length : !groups?.length;
  const counts = (f: (typeof FILTERS)[number]) => (items || []).filter((i) => (!f.kinds.length || f.kinds.includes(i.kind)) && (host === "all" || i.host === host)).length;
  const pendingN = (items || []).filter((i) => i.pending_op).length;
  const blockedN = (items || []).filter((i) => i.status === "blocked").length;

  if (forbidden) return null;  // not an admin: the card is not for them
  if (!items && err) {
    return (
      <Card id="ai-context" label="context // agents · skills · memory" className="lg:col-span-12">
        <div className="num text-[12px] text-faint">$ {err}</div>
      </Card>
    );
  }
  return (
    <Card id="ai-context" label="context // agents · skills · memory" className="lg:col-span-12"
      aside={<span className="num text-[11px] text-faint">
        {items ? `${items.length} 项` : "…"}{pendingN ? <span className="text-amber"> · {pendingN} 个待执行</span> : null}
        {blockedN ? <span className="text-red"> · {blockedN} 个含凭据已拦截</span> : null}
      </span>}>
      <HostBars stats={stats} />
      <div className="flex flex-wrap items-center gap-2">
        <Segmented id="ctx-kind" value={filter} onChange={setFilter}
          options={FILTERS.map((f) => ({ value: f.value, label: f.label, count: counts(f) }))} />
        <Segmented id="ctx-host" value={host} onChange={setHost}
          options={[{ value: "all", label: "全部主机" }, ...hosts.map((h) => ({ value: h, label: h }))]} />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="语义搜索（中英文都行）…" aria-label="搜索上下文"
          className="min-w-[200px] flex-1 rounded-full border border-line bg-white/[0.03] px-4 py-1.5 text-[13px] text-ink outline-none placeholder:text-faint focus:border-violet/60" />
      </div>
      <SkillAdvisor onOpen={setPick} />
      {searchErr && <div className="num text-[12px] text-red">$ 搜索失败：{searchErr}（下面是未经搜索的列表）</div>}
      {err && items && <div className="num text-[12px] text-amber">$ 刷新失败：{err}（显示的是上次的数据）</div>}
      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div tabIndex={0} role="region" aria-label="上下文列表" className="scroll-thin flex max-h-[560px] min-w-0 flex-col gap-0.5 overflow-y-auto pr-1">
          {!items ? <div className="num text-[12px] text-faint">加载中…</div> :
            empty ? <div className="num text-[12px] text-faint">没有匹配的条目</div> :
              hits ? hitRows.map((it) => <Row key={it.id} it={it} hosts={[it.host]} active={pick === it.id} onPick={() => setPick(it.id)} />) :
                groups!.map((g) => (
                  <div key={g.kind} className="flex flex-col gap-0.5">
                    <div className="num px-2.5 pb-0.5 pt-2 text-[11px] text-faint">
                      {GROUP_LABEL[g.kind as Kind] || g.kind} · {g.rows.length}
                    </div>
                    {g.rows.map((r) => <Row key={r.item.id} it={r.item} hosts={r.hosts}
                      active={pick !== null && r.ids.includes(pick)} onPick={() => setPick(r.item.id)} />)}
                  </div>
                ))}
        </div>
        <div className="inner min-w-0 p-3.5">
          {pick ? <Editor key={pick} id={pick} onChanged={reload} /> :
            <div className="flex h-full min-h-[200px] flex-col items-center justify-center gap-1 text-center text-[12px] text-faint">
              <span>选一项查看、编辑或删除</span>
              <span>按类别分组，组内按「常驻 tokens」排序：越靠前，每个会话越重</span>
              <span>全部主机里，内容相同的多份只占一行，标出所在主机</span>
            </div>}
        </div>
      </div>
    </Card>
  );
}
