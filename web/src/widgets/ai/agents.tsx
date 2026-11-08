// Agents sections of the AI page: talk to the Router, see every task the workers run, and follow up on one
// (homelab develop.md 24).
// Data: topic "agents" (snapshot of the hub, pushed every few seconds); task details and reports are
// fetched on demand. Messages go through the dashboard backend, which adds the hub token and your name.
import { Boundary } from "../../components/Boundary";
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Card } from "../../components/Card";
import { Num } from "../../components/Num";
import { Segmented } from "../../components/Segmented";
import { IconSend } from "../../components/icons";
import { spring } from "../../lib/motion";
import { useTopic } from "../../lib/stream";
import type { AgentExecJob, AgentExecutor, AgentMessage, AgentState, AgentTask, AgentTaskDetail, AgentsTopic, AiLiveNode, AiLiveTopic } from "../../lib/types";

// Links written by speculative workers come from untrusted issue text: only links into our own Forgejo
// (git.dev.example.com, where D6 issues and draft PRs live since 2026-11-07) become links.
const gh = (u?: string | null) => (u && /^https:\/\/git\.dev\.example\.com\/[\w.-]+\/[\w.-]+\//.test(u) ? u : undefined);

const STATE: Record<AgentState, { label: string; color: string }> = {
  progress: { label: "进行中", color: "var(--color-blue)" },
  waiting: { label: "等你回复", color: "var(--color-amber)" },
  ready: { label: "可验收", color: "var(--color-green)" },
  blocked: { label: "需要决定", color: "var(--color-orange)" },
  failed: { label: "失败", color: "var(--color-red)" },
  dropped: { label: "已放弃", color: "var(--color-faint)" },
};

function ago(ts: number) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "刚刚";
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`;
  return `${Math.floor(s / 86400)} 天前`;
}

class Unreachable extends Error {}

async function post(path: string, text: string) {
  let r: Response;
  try {
    r = await fetch(path, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" },
      body: JSON.stringify({ text }),
    });
  } catch {
    throw new Unreachable("unreachable"); // the request never reached the server
  }
  if (!r.ok) throw new Error((await r.json().catch(() => ({})))?.error || `HTTP ${r.status}`);
}

function Chip({ state }: { state: AgentState }) {
  const s = STATE[state] ?? STATE.progress;
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px]"
      style={{ color: s.color, borderColor: `color-mix(in srgb, ${s.color} 40%, transparent)` }}>
      <span className={`h-1.5 w-1.5 rounded-full ${state === "progress" ? "animate-pulse" : ""}`} style={{ background: s.color }} />
      {s.label}
    </span>
  );
}

// Text box that sends with Enter (Shift+Enter for a new line).
function Composer({ placeholder, onSend, autoFocusEvent }: { placeholder: string; onSend: (t: string) => Promise<void>; autoFocusEvent?: string }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!autoFocusEvent) return;
    const focus = () => ref.current?.focus();
    if (new URLSearchParams(location.search).get("compose")) focus();
    window.addEventListener(autoFocusEvent, focus);
    return () => window.removeEventListener(autoFocusEvent, focus);
  }, [autoFocusEvent]);
  const send = async () => {
    const t = text.trim();
    if (!t || busy) return;
    setBusy(true);
    setErr("");
    try {
      await onSend(t);
      setText("");
    } catch (e) {
      const offline = e instanceof Unreachable;
      setErr(offline ? "发送失败：连不上服务器，消息没有发出，内容还在输入框里" : `发送失败：${e instanceof Error ? e.message : "未知错误"}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div onClick={(e) => e.stopPropagation()}>
      <div className="inner flex items-end gap-2 p-2 focus-within:border-violet/60">
        <textarea ref={ref} value={text} onChange={(e) => setText(e.target.value)} rows={2} placeholder={placeholder} aria-label={placeholder}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
          className="min-h-[44px] flex-1 resize-none bg-transparent px-2 py-1.5 text-[14px] text-ink outline-none placeholder:text-faint" />
        <motion.button whileTap={{ scale: 0.9 }} onClick={send} disabled={busy || !text.trim()} aria-label={busy ? "发送中" : "发送"} title="发送（Enter）"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-violet to-blue text-white disabled:opacity-40">
          <IconSend size={17} />
        </motion.button>
      </div>
      {err && <div role="alert" className="mt-1.5 text-[12px] text-red">$ {err}</div>}
    </div>
  );
}

const JOB: Record<string, { label: string; color: string }> = {
  queued: { label: "排队", color: "var(--color-amber)" },
  claimed: { label: "执行中", color: "var(--color-blue)" },
  done: { label: "完成", color: "var(--color-green)" },
  failed: { label: "失败", color: "var(--color-red)" },
  cancelled: { label: "取消", color: "var(--color-faint)" },
};
const CAP: Record<string, string> = {
  transcribe: "视频转笔记", obsidian_read: "读 Obsidian", obsidian_write: "写 Obsidian",
  claude_task: "本机 Claude", file_report: "归档报告",
};

function JobRow({ j }: { j: AgentExecJob }) {
  const s = JOB[j.status] ?? JOB.queued;
  return (
    <div className="flex min-w-0 items-baseline gap-2 border-t border-dashed border-line py-1.5 text-[12px] first:border-t-0">
      <span className="num w-10 shrink-0 text-faint">#{j.id}</span>
      <span className="shrink-0" style={{ color: s.color }}>{s.label}</span>
      <span className="shrink-0 text-ink">{CAP[j.capability] ?? j.capability}</span>
      {j.task_id != null && <span className="shrink-0 text-violet">任务 #{j.task_id}</span>}
      <span className="truncate text-faint" title={j.error || j.summary}>{j.error ? `$ ${j.error}` : j.summary}</span>
      <span className="num ml-auto w-20 shrink-0 text-right text-faint">{ago(j.finished_ts || j.claimed_ts || j.ts)}</span>
    </div>
  );
}

// The Mac executor (D9): online when it checked in within the last 90 s; its jobs wait in the hub while it is off.
function Executor({ executors, jobs }: { executors: AgentExecutor[]; jobs: AgentExecJob[] }) {
  const mac = executors.find((e) => e.name === "mac");
  return (
    <Card id="agents-executor" label="agents // mac executor" className="lg:col-span-6"
      aside={<span className="flex items-center gap-1.5 text-[11px]" style={{ color: mac?.online ? "var(--color-green)" : "var(--color-faint)" }}>
        <span className={`h-2 w-2 rounded-full ${mac?.online ? "animate-pulse" : ""}`} style={{ background: "currentColor" }} />
        {mac ? (mac.online ? "在线" : `离线 · ${mac.last_seen ? ago(mac.last_seen) : "从未连接"}`) : "未安装"}
        {mac && mac.queued > 0 && <span className="text-amber"> · 排队 {mac.queued}</span>}
      </span>}>
      <div tabIndex={0} role="region" aria-label="Mac 任务列表" className="scroll-thin flex max-h-60 flex-col overflow-y-auto">
        {jobs.map((j) => <JobRow key={j.id} j={j} />)}
        {!jobs.length && <div className="py-6 text-center text-[13px] text-faint">还没有 Mac 任务。worker 需要转写视频、读写 Obsidian、本机 Claude 或归档报告时会派到这里。</div>}
      </div>
    </Card>
  );
}

// D6: new Forgejo issues; a speculative worker opens a draft (WIP) PR on Forgejo only when it reproduced and fixed the issue.
function Speculative({ spec, tasks }: { spec: NonNullable<AgentsTopic["speculative"]>; tasks: AgentTask[] }) {
  const runs = tasks.filter((t) => t.kind === "speculative");
  const fresh = spec.issues.filter((i) => !i.task_id);
  const mode = { off: "关闭", observe: "观察模式（只记录）", on: "开启" }[spec.mode] ?? spec.mode;
  return (
    <Card id="agents-speculative" label="agents // speculative" className="lg:col-span-6"
      aside={<span className="text-[11px] text-faint">{mode} · {spec.repos.length} 个仓库</span>}>
      <div tabIndex={0} role="region" aria-label="推测执行列表" className="scroll-thin flex max-h-60 flex-col overflow-y-auto">
        {runs.map((t) => (
          <div key={`t${t.id}`} className="flex min-w-0 items-baseline gap-2 border-t border-dashed border-line py-1.5 text-[12px] first:border-t-0">
            <Chip state={t.state} />
            <span className="truncate text-ink">{t.title}</span>
            {gh(t.pr_url) && <a href={gh(t.pr_url)} target="_blank" rel="noopener noreferrer" className="shrink-0 text-blue">草稿 PR ↗</a>}
            <span className="truncate text-faint">{t.pr_url ? "" : t.summary}</span>
          </div>
        ))}
        {fresh.map((i) => (
          <div key={`${i.repo}#${i.number}`} className="flex min-w-0 items-baseline gap-2 border-t border-dashed border-line py-1.5 text-[12px] first:border-t-0">
            {gh(i.url) ? <a href={gh(i.url)} target="_blank" rel="noopener noreferrer" className="num shrink-0 text-blue">{i.repo}#{i.number}</a>
              : <span className="num shrink-0 text-faint">{i.repo}#{i.number}</span>}
            <span className="truncate text-ink">{i.title}</span>
            <span className="ml-auto shrink-0 text-faint">{i.decision}</span>
          </div>
        ))}
        {!runs.length && !fresh.length && <div className="py-6 text-center text-[13px] text-faint">还没有新 issue。</div>}
      </div>
    </Card>
  );
}

function Feed({ messages, tasks }: { messages: AgentMessage[]; tasks: AgentTask[] }) {
  const title = (id: number | null) => tasks.find((t) => t.id === id)?.title;
  return (
    <div tabIndex={0} role="region" aria-label="Router 消息" className="scroll-thin flex max-h-[420px] flex-col gap-2 overflow-y-auto pr-1">
      <AnimatePresence initial={false}>
        {messages.map((m) => (
          <motion.div key={m.id} layout initial={{ opacity: 0, y: -10, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={spring.soft} className="inner px-3 py-2.5">
            <div className="flex items-center gap-2 text-[11px] text-faint">
              <span className="num text-violet">router</span>
              <span>→ {m.thread.startsWith("slack:") ? "Slack" : m.thread === "dashboard" ? "看板" : m.thread}</span>
              {m.task_id != null && <span className="truncate">· #{m.task_id} {title(m.task_id)}</span>}
              <span className="ml-auto shrink-0">{ago(m.ts)}</span>
            </div>
            <div className="mt-1 text-[13.5px] leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere] text-ink">{m.text}</div>
          </motion.div>
        ))}
      </AnimatePresence>
      {!messages.length && <div className="py-6 text-center text-[13px] text-faint">还没有消息。给 Router 发第一条吧。</div>}
    </div>
  );
}

function TaskDetail({ id }: { id: number }) {
  const [d, setD] = useState<AgentTaskDetail | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let alive = true;
    fetch(`/api/agents/tasks/${id}`).then((r) => (r.ok ? r.json() : null)).then((j) => alive && setD(j)).catch(() => {});
    const t = setTimeout(() => setTick((x) => x + 1), 5000);
    return () => { alive = false; clearTimeout(t); };
  }, [id, tick]);
  if (!d) return <div className="h-24 animate-pulse rounded-lg bg-white/[0.03]" />;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="flex min-w-0 flex-col gap-3">
        <div>
          <div className="label mb-1">任务说明</div>
          <div tabIndex={0} role="region" aria-label="任务说明" className="inner scroll-thin max-h-48 overflow-y-auto px-3 py-2 text-[12.5px] whitespace-pre-wrap text-muted">{d.spec}</div>
        </div>
        {gh(d.pr_url) && (
          <a href={gh(d.pr_url)} target="_blank" rel="noopener noreferrer"
            className="inline-flex w-fit items-center rounded-full border border-line px-3 py-1 text-[12px] text-green transition hover:border-violet/60">
            草稿 PR ↗
          </a>
        )}
        {!!d.exec_jobs?.length && (
          <div>
            <div className="label mb-1">Mac 任务</div>
            <div className="inner px-3 py-1">{d.exec_jobs.map((j) => <JobRow key={j.id} j={j} />)}</div>
          </div>
        )}
        {d.has_report && (
          <a href={`/api/agents/tasks/${id}/report`} target="_blank" rel="noopener"
            className="inline-flex w-fit items-center rounded-full border border-line px-3 py-1 text-[12px] text-blue transition hover:border-violet/60">
            打开完整报告 REPORT.md ↗
          </a>
        )}
        <Composer placeholder={`给 #${id} 补充说明或回答它的问题…`} onSend={(t) => post(`/api/agents/tasks/${id}/messages`, t)} />
      </div>
      <div className="min-w-0">
        <div className="label mb-1">步骤</div>
        <div tabIndex={0} role="region" aria-label="任务步骤" className="scroll-thin flex max-h-72 flex-col overflow-y-auto">
          {d.steps.map((s, i) => (
            <div key={i} className="flex min-w-0 items-baseline gap-2 border-t border-dashed border-line py-1.5 text-[12px]">
              <span className="num w-20 shrink-0 text-faint">{ago(s.ts)}</span>
              <span className="shrink-0 text-violet">{s.actor}</span>
              <span className="shrink-0 text-ink">{s.step}</span>
              <span className="truncate text-faint">{s.note}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function Tasks({ tasks }: { tasks: AgentTask[] }) {
  const [filter, setFilter] = useState<"all" | "active" | "attention" | "done">("all");
  const [open, setOpen] = useState<number | null>(null);
  const shown = tasks.filter((t) =>
    filter === "all" ? true
      : filter === "active" ? ["queued", "running"].includes(t.status)
        : filter === "attention" ? Boolean(t.attention) || ["waiting", "blocked", "ready"].includes(t.state)
          : !["queued", "running"].includes(t.status));
  return (
    <Card id="agents-tasks" label="agents // tasks" className="lg:col-span-12"
      aside={<span onClick={(e) => e.stopPropagation()}><Segmented id="agent-filter" value={filter} onChange={setFilter}
        options={[{ value: "all", label: "全部", count: tasks.length },
          { value: "active", label: "运行中", count: tasks.filter((t) => ["queued", "running"].includes(t.status)).length },
          { value: "attention", label: "要你处理", count: tasks.filter((t) => Boolean(t.attention) || ["waiting", "blocked", "ready"].includes(t.state)).length },
          { value: "done", label: "已结束" }]} /></span>}>
      <div className="flex flex-col">
        <AnimatePresence initial={false}>
          {shown.map((t) => (
            <motion.div key={t.id} layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={spring.soft}
              className="border-t border-line first:border-t-0">
              <button onClick={() => setOpen(open === t.id ? null : t.id)} aria-expanded={open === t.id} aria-controls={`task-${t.id}`}
                className="flex w-full min-w-0 items-center gap-3 py-3 text-left transition hover:bg-white/[0.02]">
                <span className="num w-10 shrink-0 text-[12px] text-faint">#{t.id}</span>
                <Chip state={t.state} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[14px] text-ink">{t.title}</div>
                  <div className="truncate text-[12px] text-faint">{t.attention ? <span className="text-amber">⚑ {t.attention}</span> : t.summary || "…"}</div>
                </div>
                <span className="num hidden shrink-0 text-[11px] text-faint sm:inline">{t.model} · 第 {t.step} 步</span>
                <span className="num w-20 shrink-0 text-right text-[11px] text-faint">{ago(t.updated || t.ts)}</span>
              </button>
              <AnimatePresence>
                {open === t.id && (
                  <motion.div id={`task-${t.id}`} initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                    transition={spring.soft} className="overflow-hidden">
                    <div className="pb-4 pl-[52px]">
                      {t.summary && <p className="mb-3 text-[13px] leading-relaxed text-muted">{t.summary}</p>}
                      <TaskDetail id={t.id} />
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          ))}
        </AnimatePresence>
        {!shown.length && <div className="py-8 text-center text-[13px] text-faint">没有任务</div>}
      </div>
    </Card>
  );
}

// Orca machines and the Claude / Codex agents open on each (topic "ailive": pve01 polls every machine
// each minute). running = mid-turn, background = a command it started still runs, idle = waits for a person.
const MACHINE: Record<string, string> = { mbp: "MacBook", macmini: "Mac mini", "win-station": "Windows" };
const MACHINE_ORDER = ["mbp", "macmini", "orca01", "orca02", "ubuntu-5090", "win-station"];
const machineRank = (n: string) => (MACHINE_ORDER.includes(n) ? MACHINE_ORDER.indexOf(n) : MACHINE_ORDER.length);
const NODE_COLOR: Record<string, string> = {
  running: "var(--color-green)", background: "var(--color-cyan)", idle: "var(--color-muted)",
  unknown: "var(--color-amber)", offline: "var(--color-faint)",
};
const NODE_LABEL: Record<string, string> = { running: "运行中", background: "后台", idle: "空闲", unknown: "未知", offline: "离线" };

function tally(n: AiLiveNode) {
  const c = { claude: 0, codex: 0, active: 0 };
  for (const x of n.sessions ?? []) {
    if (x.tool === "claude") c.claude++;
    else if (x.tool === "codex") c.codex++;
    if (x.state !== "idle") c.active++;
  }
  return c;
}

function OrcaAgents() {
  const live = useTopic<AiLiveTopic>("ailive");
  const nodes = [...(live?.nodes ?? [])]
    .map((n) => (live?.stale && n.state !== "offline" ? { ...n, state: "unknown" as const } : n))
    .sort((a, b) => machineRank(a.node) - machineRank(b.node) || a.node.localeCompare(b.node));
  const on = nodes.filter((n) => n.state !== "offline");
  const sum = on.reduce((t, n) => { const c = tally(n); return { claude: t.claude + c.claude, codex: t.codex + c.codex, active: t.active + c.active }; },
    { claude: 0, codex: 0, active: 0 });
  const tiles = [
    { label: "Orca 机器", value: on.length, sub: `/ ${nodes.length}`, color: "var(--color-violet)" },
    { label: "工作中", value: sum.active, sub: "", color: "var(--color-green)" },
    { label: "Claude", value: sum.claude, sub: "", color: "var(--color-blue)" },
    { label: "Codex", value: sum.codex, sub: "", color: "var(--color-amber)" },
  ];
  return (
    <Card id="agents-counts" label="orca // agents" className="lg:col-span-4">
      {live && !live.ok && <div className="text-[13px] text-amber">$ {live.error ?? "读不到 Orca 机器状态"}</div>}
      <div className="grid grid-cols-2 gap-2">
        {tiles.map((t) => (
          <div key={t.label} className="inner px-3 py-2.5">
            <div className="flex items-center gap-2 text-[12px] text-muted">
              <span className="h-2 w-2 rounded-full" style={{ background: t.color }} />{t.label}
            </div>
            <div className="mt-1 flex items-baseline gap-1">
              <Num value={t.value} className="text-[24px] font-semibold text-ink" />
              {t.sub && <span className="num text-[13px] text-faint">{t.sub}</span>}
            </div>
          </div>
        ))}
      </div>
      <div className="mt-3 flex flex-col">
        {nodes.map((n) => {
          const c = tally(n);
          const off = n.state === "offline";
          return (
            <div key={n.node} className="grid grid-cols-[10px_minmax(0,1fr)_auto] items-center gap-2 border-t border-dashed border-line py-1.5 text-[12.5px] first:border-t-0">
              <span className={`h-2 w-2 rounded-full ${n.state === "running" ? "animate-pulse" : ""}`} style={{ background: NODE_COLOR[n.state] }} />
              <span className={`min-w-0 truncate ${off ? "text-faint" : "text-ink"}`}>
                {MACHINE[n.node] ?? n.node}
                {(off || n.state === "unknown") && <span className="text-faint"> · {NODE_LABEL[n.state]}</span>}
              </span>
              <span className="num text-right text-[12px] text-muted">
                {off ? <span className="text-faint">—</span> : (<>
                  <span className="text-blue">claude {c.claude}</span>
                  <span className="text-faint"> · </span>
                  <span className="text-amber">codex {c.codex}</span>
                  {c.active > 0 && <span className="text-green"> · 工作中 {c.active}</span>}
                </>)}
              </span>
            </div>
          );
        })}
        {live?.ok && !nodes.length && <div className="py-3 text-center text-[12px] text-faint">没有 Orca 机器的数据</div>}
      </div>
      <p className="mt-2 text-[11.5px] leading-relaxed text-faint">
        每台 Orca 机器上开着的 Claude / Codex 会话，pve01 每分钟轮询一次。「工作中」= 正在跑一轮或有后台命令；其余在等人。
      </p>
    </Card>
  );
}

// Router chat (8 columns) and the task-state counts (4 columns).
export function AgentsCommand({ data }: { data?: AgentsTopic }) {
  const tasks = Array.isArray(data?.tasks) ? data.tasks : [];
  return (
    <>
      <Card id="agents-router" label="agents // router" className="lg:col-span-8"
        aside={<span className="text-[11px] text-faint">Enter 发送 · Shift+Enter 换行 · 也可以在 Slack #agents 里说</span>}>
        {data && !data.ok && <div className="text-[13px] text-amber">$ {data.error === "agents not configured" ? "Agents 还没部署或没有配置令牌" : data.error}</div>}
        {data?.router_error && <div className="text-[13px] text-red">$ Router 暂停：{data.router_error}</div>}
        <Composer placeholder="说你要做什么，比如：调研一下 … 并写成报告" onSend={(t) => post("/api/agents/messages", t)} autoFocusEvent="agents-compose" />
        <Feed messages={data?.outbox ?? []} tasks={tasks} />
      </Card>
      <Boundary label="orca // agents" className="card lg:col-span-4"><OrcaAgents /></Boundary>
    </>
  );
}

// Every worker task, full width.
export function AgentsTasks({ data }: { data?: AgentsTopic }) {
  const tasks = Array.isArray(data?.tasks) ? data.tasks : [];
  return <Boundary label="agents // tasks" className="card mt-2 lg:col-span-12"><Tasks tasks={tasks} /></Boundary>;
}

// Where the work runs besides the cluster: the Mac executor and the speculative issue runs (6 + 6).
export function AgentsRunners({ data }: { data?: AgentsTopic }) {
  const tasks = Array.isArray(data?.tasks) ? data.tasks : [];
  return (
    <>
      {data?.executors && <Boundary label="agents // mac" className="card mt-2 lg:col-span-6"><Executor executors={data.executors} jobs={data.exec_jobs ?? []} /></Boundary>}
      {data?.speculative && <Boundary label="agents // speculative" className="card mt-2 lg:col-span-6"><Speculative spec={data.speculative} tasks={tasks} /></Boundary>}
    </>
  );
}
