// AI tasks monitor (topic "ailive"): per machine, whether an agent is working right now or idle.
// pve01 polls every machine each minute (homelab hosts/pve/ai-usage, ai_usage.py live). Claude Code
// reports each open session's own status: running (a turn in progress), background (the turn ended
// but a command it started still runs, e.g. a backtest) or idle (waiting for a person). Codex is
// running between task_started and task_complete. One panel per instance (orca01, orca02, macmini, ...)
// lists all of its sessions; the detail sheet shows the same lists untruncated.
import { Card } from "../../components/Card";
import type { AiLiveNode, AiLiveSession, AiLiveState, AiLiveTopic } from "../../lib/types";
import { ago } from "./format";

const STATE: Record<AiLiveState, { label: string; text: string; dot: string }> = {
  running: { label: "运行中", text: "text-green", dot: "bg-green" },
  background: { label: "后台任务", text: "text-cyan", dot: "bg-cyan" },
  idle: { label: "空闲", text: "text-muted", dot: "bg-faint" },
  unknown: { label: "未知", text: "text-amber", dot: "bg-amber" },
  offline: { label: "离线", text: "text-red", dot: "bg-red" },
};

function Dot({ state }: { state: AiLiveState }) {
  const s = STATE[state];
  return (
    <span className="relative inline-flex h-2 w-2 shrink-0">
      {state === "running" && <span className={`live-ping absolute inline-flex h-full w-full rounded-full ${s.dot} opacity-60`} />}
      <span className={`relative inline-flex h-2 w-2 rounded-full ${s.dot}`} />
    </span>
  );
}

function SessionRow({ s }: { s: AiLiveSession }) {
  return (
    <div className="grid grid-cols-[10px_52px_minmax(0,1fr)_72px] items-center gap-2 text-[12px]">
      <Dot state={s.state} />
      <span className="num text-[11px] text-faint">{s.tool}</span>
      <span className="min-w-0 truncate">
        <span className="text-ink">{s.project}</span>
        {s.title && <span className="text-faint"> · {s.title}</span>}
      </span>
      <span className="num truncate text-right text-[11px] text-faint">{ago(s.last)}</span>
    </div>
  );
}

// A stale snapshot (the backend could not reach Prometheus) must not keep showing "running".
const shown = (n: AiLiveNode, stale?: boolean): AiLiveNode => (stale && n.state !== "offline" ? { ...n, state: "unknown" } : n);
const sessionKey = (x: AiLiveSession, i: number) => `${x.tool}:${x.id || x.project}:${i}`;

// Instances in a fixed order, so panels do not jump around as states change.
const ORDER = ["orca01", "orca02", "macmini", "mbp"];
const rank = (node: string) => (ORDER.includes(node) ? ORDER.indexOf(node) : ORDER.length);
const byInstance = (a: AiLiveNode, b: AiLiveNode) => rank(a.node) - rank(b.node) || a.node.localeCompare(b.node);

function TaskRow({ x }: { x: AiLiveSession }) {
  const st = STATE[x.state];
  const idle = x.state === "idle";
  return (
    <div className="grid grid-cols-[8px_minmax(0,1fr)_auto] items-center gap-2 text-[12px]" title={x.title || x.project}>
      <span className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />
      <span className={`min-w-0 truncate ${idle ? "text-faint" : "text-muted"}`}>
        <span className={idle ? "text-faint" : "text-ink"}>{x.project}</span>{x.title ? ` · ${x.title}` : ""}
      </span>
      <span className="num shrink-0 text-right text-[10.5px]">
        <span className={st.text}>{st.label}</span><span className="text-faint"> · {ago(x.last)}</span>
      </span>
    </div>
  );
}

function InstancePanel({ n }: { n: AiLiveNode }) {
  const s = STATE[n.state];
  const counts: [number, string, string][] = [[n.running, "运行", "text-green"], [n.background, "后台", "text-cyan"], [n.idle, "空闲", "text-faint"]];
  return (
    <div className="inner flex min-w-0 flex-col gap-2.5 px-3.5 py-3">
      <div className="flex items-center gap-2">
        <Dot state={n.state} />
        <span className="truncate text-[14px] text-ink">{n.node}</span>
        <span className={`num text-[11px] ${s.text}`}>{s.label}</span>
        <span className="num ml-auto shrink-0 text-[11px]">
          {counts.map(([v, label, cls], i) => (
            <span key={label} className={v ? cls : "text-faint/50"}>{i ? " · " : ""}{label} {v}</span>
          ))}
        </span>
      </div>
      <div className="h-px bg-white/[0.06]" />
      {n.state === "offline" || n.state === "unknown" ? (
        <div className="num text-[12px] text-faint">
          {n.state === "offline" ? "连不上这台机器" : n.polled ? `上次轮询 ${ago(n.polled)}，状态未知` : "从未轮询"}
        </div>
      ) : n.sessions.length ? (
        <div tabIndex={0} role="region" aria-label={`${n.node} 的任务`} className="flex max-h-[232px] min-w-0 flex-col gap-1.5 overflow-y-auto pr-1">
          {n.sessions.map((x, i) => <TaskRow key={sessionKey(x, i)} x={x} />)}
        </div>
      ) : (
        <div className="text-[12px] text-faint">没有打开的会话</div>
      )}
    </div>
  );
}

export function LiveCard({ d }: { d: AiLiveTopic }) {
  const nodes = d.nodes.map((n) => shown(n, d.stale)).sort(byInstance);
  const idle = nodes.filter((n) => n.state === "idle").length;
  const detail = (
    <div className="flex flex-col gap-5">
      {nodes.map((n) => (
        <div key={n.node} className="flex flex-col gap-1.5">
          <div className="flex items-center gap-2 text-[13px]">
            <Dot state={n.state} /><span className="text-ink">{n.node}</span>
            <span className={`num text-[11px] ${STATE[n.state].text}`}>{STATE[n.state].label}</span>
            <span className="num ml-auto text-[11px] text-faint">运行 {n.running} · 后台 {n.background} · 空闲 {n.idle}</span>
          </div>
          {n.sessions.length ? n.sessions.map((s, i) => <SessionRow key={sessionKey(s, i)} s={s} />) :
            <div className="text-[12px] text-faint">没有打开的会话</div>}
        </div>
      ))}
    </div>
  );
  return (
    <Card id="ai-live" label="ai tasks // live" className="lg:col-span-12" detail={detail} detailTitle="AI 任务 · 各机器会话"
      aside={<span className="num text-[11px]">
        <span className="text-green">{d.running} 个运行中</span> <span className="text-cyan">· {d.background} 个后台</span> <span className="text-faint">· {idle} 台空闲{d.stale ? " · 数据过期" : ""}</span>
      </span>}>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {nodes.map((n) => <InstancePanel key={n.node} n={n} />)}
      </div>
    </Card>
  );
}
