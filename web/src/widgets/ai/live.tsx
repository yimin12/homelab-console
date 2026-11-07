// AI tasks monitor (topic "ailive"): per machine, whether an agent is working right now or idle.
// pve01 polls every machine each minute (homelab hosts/pve/ai-usage, ai_usage.py live). Claude Code
// reports each open session's own status: running (a turn in progress), background (the turn ended
// but a command it started still runs, e.g. a backtest) or idle (waiting for a person). Codex is
// running between task_started and task_complete. The detail sheet lists every session.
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

function NodeTile({ n }: { n: AiLiveNode }) {
  const s = STATE[n.state];
  const busy = n.sessions.filter((x) => x.state !== "idle");  // running first, then background (server order)
  return (
    <div className="inner flex min-w-0 flex-col gap-2 px-3 py-2.5">
      <div className="flex items-center gap-2">
        <Dot state={n.state} />
        <span className="truncate text-[13px] text-ink">{n.node}</span>
        <span className={`num ml-auto shrink-0 text-[11px] ${s.text}`}>
          {s.label}{n.state === "running" && n.running > 1 ? ` ×${n.running}` : ""}{n.state === "running" && n.background ? ` · 后台 ${n.background}` : n.state === "background" && n.background > 1 ? ` ×${n.background}` : ""}
        </span>
      </div>
      {n.state === "running" || n.state === "background" ? (
        <div className="flex min-w-0 flex-col gap-1">
          {busy.slice(0, 3).map((x, i) => (
            <div key={sessionKey(x, i)} className="flex min-w-0 items-center gap-1.5 text-[11px] text-muted" title={x.title || x.project}>
              <span className={`h-1 w-1 shrink-0 rounded-full ${STATE[x.state].dot}`} />
              <span className="truncate">{x.project}{x.title ? ` · ${x.title}` : ""}</span>
            </div>
          ))}
          {busy.length > 3 && <div className="text-[11px] text-faint">还有 {busy.length - 3} 个</div>}
        </div>
      ) : (
        <div className="num truncate text-[11px] text-faint">
          {n.state === "offline" ? "连不上这台机器" : n.state === "unknown" ? (n.polled ? `上次轮询 ${ago(n.polled)}` : "从未轮询") :
            n.idle ? `${n.idle} 个会话等待输入` : "没有打开的会话"}
        </div>
      )}
    </div>
  );
}

export function LiveCard({ d }: { d: AiLiveTopic }) {
  const nodes = d.nodes.map((n) => shown(n, d.stale));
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
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5">
        {nodes.map((n) => <NodeTile key={n.node} n={n} />)}
      </div>
    </Card>
  );
}
