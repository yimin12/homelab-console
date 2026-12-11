// AI usage (topic "ai", from pve01's ai_usage_* metrics): cost KPIs, 30 days of stacked daily bars
// with per-machine hover detail, the machine table whose total row equals the KPIs, today's activity,
// subscription quotas, projects and the Orca fleet totals. Everything the old ops-panel card showed.
import { useMemo, useState } from "react";
import { motion } from "motion/react";
import { Card } from "../../components/Card";
import { Num } from "../../components/Num";
import { spring } from "../../lib/motion";
import type { AiTopic } from "../../lib/types";
import { ago, NODE_COLORS, nyTime, tok, usd } from "./format";

const usdNum = (v: number) => usd(v);

export function useNodeColors(d: AiTopic) {
  return useMemo(() => Object.fromEntries(d.nodes.map((n, i) => [n.name, NODE_COLORS[i % NODE_COLORS.length]])), [d.nodes]);
}

// Right after midnight (New York) nothing has been collected for the new day yet.
export const isPending = (d: AiTopic) => Boolean(d.collected && d.day_start && d.collected < d.day_start);

function Kpi({ label, value, fmt, glow }: { label: string; value: number | null; fmt: (v: number) => string; glow?: boolean }) {
  return (
    <div className="inner min-w-0 px-3 py-2.5">
      <div className={`truncate text-[22px] leading-tight font-semibold text-violet ${glow ? "glow" : ""}`}>
        {value === null ? <span className="num">—</span> : <Num value={value} format={fmt} />}
      </div>
      <div className="truncate text-[11px] text-faint">{label}</div>
    </div>
  );
}

function DailyBars({ d, colors }: { d: AiTopic; colors: Record<string, string> }) {
  const days = d.daily;
  const totals = days.map((x) => Object.values(x.by_node).reduce((a, b) => a + b, 0));
  const max = Math.max(1, ...totals);
  const [hover, setHover] = useState<number | null>(null);
  const h = hover !== null ? days[hover] : null;
  return (
    <div className="relative">
      <div className="flex h-[120px] items-end gap-[3px]" onPointerLeave={() => setHover(null)}>
        {days.map((x, i) => (
          <div key={x.day} className="relative flex h-full min-w-0 flex-1 cursor-crosshair flex-col justify-end"
            onPointerEnter={() => setHover(i)}>
            <motion.div className="flex w-full flex-col-reverse overflow-hidden rounded-t-[3px]"
              style={{ height: `${Math.max(totals[i] / max, totals[i] ? 0.02 : 0) * 100}%`, originY: 1, opacity: hover === null || hover === i ? 1 : 0.45 }}
              initial={{ scaleY: 0 }} animate={{ scaleY: 1 }} transition={{ ...spring.soft, delay: 0.1 + i * 0.018 }}>
              {d.nodes.map((n) => {
                const v = x.by_node[n.name] || 0;
                return v ? <span key={n.name} style={{ height: `${(v / totals[i]) * 100}%`, background: colors[n.name] }} /> : null;
              })}
            </motion.div>
            {i === days.length - 1 && <span className="absolute -top-1 left-1/2 h-1 w-1 -translate-x-1/2 rounded-full bg-amber" />}
          </div>
        ))}
      </div>
      <div className="num mt-1 flex justify-between text-[10px] text-faint">
        <span>{days[0]?.day}</span><span>今天</span>
      </div>
      {h && hover !== null && (
        <motion.div className="pointer-events-none absolute top-0 z-10 min-w-[150px] rounded-lg border border-line bg-[#140f2a]/95 px-3 py-2 text-[11px] shadow-xl"
          initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0, left: `${Math.min(72, Math.max(0, (hover / days.length) * 100 - 8))}%` }}
          transition={spring.snappy}>
          <div className="num flex justify-between gap-3 text-ink"><span>{h.day}</span><span>{usd(totals[hover])}</span></div>
          {d.nodes.filter((n) => h.by_node[n.name]).map((n) => (
            <div key={n.name} className="num mt-0.5 flex items-center gap-2 text-muted">
              <span className="h-2 w-2 rounded-sm" style={{ background: colors[n.name] }} />{n.name}
              <span className="ml-auto">{usd(h.by_node[n.name])}</span>
            </div>
          ))}
        </motion.div>
      )}
    </div>
  );
}

function MachineTable({ d, colors }: { d: AiTopic; colors: Record<string, string> }) {
  const pending = isPending(d);
  // Fixed money columns would need ~300 px; on a 320 px phone they shrink to 58 px each instead of
  // pushing the page wider than the screen.
  const cols = "grid grid-cols-[10px_minmax(0,1fr)_repeat(3,minmax(58px,76px))] items-center gap-1.5 sm:grid-cols-[14px_minmax(0,1fr)_76px_86px_86px] sm:gap-2";
  return (
    <div className="text-[12px] sm:text-[13px]">
      <div className={`${cols} border-b border-line pb-1 text-[11px] text-faint`}>
        <span /><span>机器</span><span className="text-right">今天</span><span className="text-right">7 天</span><span className="text-right">30 天</span>
      </div>
      {d.nodes.map((n, i) => {
        const stale = !n.up || Date.now() / 1000 - n.last_ok > 1800;
        return (
          <motion.div key={n.name} className={`${cols} border-b border-dashed border-line py-1.5`}
            initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ ...spring.soft, delay: 0.15 + i * 0.05 }}
            title={`${n.name}\n最近采集 ${n.last_ok ? ago(n.last_ok) : "从未"}${n.up ? "" : "\n最近一次采集失败（机器离线？），显示的是上次的数据"}\n累计 ${usd(n.total)} · 30 天 ${tok(n.tokens30)} token`}>
            <span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: colors[n.name] }} />
            <span className={`truncate ${stale ? "text-amber" : "text-ink"}`}>{n.name}{stale ? " ⚠" : ""}</span>
            <span className="num text-right">{pending ? "—" : <Num value={n.today} format={usdNum} />}</span>
            <span className="num text-right"><Num value={n.week} format={usdNum} /></span>
            <span className="num text-right"><Num value={n.days30} format={usdNum} /></span>
          </motion.div>
        );
      })}
      <div className={`${cols} pt-1.5 font-semibold`}>
        <span /><span className="truncate">合计（= 上方数字）</span>
        <span className="num text-right">{pending ? "—" : usd(d.sum.today)}</span>
        <span className="num text-right">{usd(d.sum.week)}</span>
        <span className="num text-right">{usd(d.sum.days30)}</span>
      </div>
    </div>
  );
}

function ModelsDetail({ d, colors }: { d: AiTopic; colors: Record<string, string> }) {
  const mmax = Math.max(0.01, ...d.models.map((m) => m.usd));
  const pmax = Math.max(0.01, ...d.projects.map((p) => p.usd));
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div>
        <div className="label mb-3">近 30 天 · 按模型</div>
        <div className="flex flex-col gap-2">
          {d.models.map((m) => (
            <div key={m.model} className="inner px-3 py-2">
              <div className="flex items-baseline gap-2 text-[13px]">
                <span className="truncate text-ink">{m.model}</span><span className="text-[11px] text-faint">{m.tool}</span>
                <span className="num ml-auto">{usd(m.usd)}</span>
              </div>
              <div className="mt-1.5 flex items-center gap-2">
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
                  <motion.div className="h-full rounded-full bg-gradient-to-r from-violet to-blue" style={{ originX: 0 }}
                    initial={{ scaleX: 0 }} animate={{ scaleX: m.usd / mmax }} transition={spring.soft} />
                </div>
                <span className="num w-16 text-right text-[11px] text-faint">{tok(m.tokens)}</span>
              </div>
            </div>
          ))}
          {d.unpriced.length > 0 && <div className="text-[12px] text-red">没有价格的模型（未计入花费）：{d.unpriced.join(", ")}</div>}
        </div>
      </div>
      <div>
        <div className="label mb-3">近 30 天 · 按项目</div>
        <div className="flex flex-col gap-2">
          {d.projects.map((p) => (
            <div key={p.project} className="inner px-3 py-2">
              <div className="flex items-baseline gap-2 text-[13px]">
                <span className="truncate text-ink">{p.project}</span>
                <span className="truncate text-[11px] text-faint">{p.nodes.join(", ")}</span>
                <span className="num ml-auto">{usd(p.usd)}</span>
              </div>
              <div className="mt-1.5 flex h-1.5 gap-[2px]">
                {p.nodes.map((n) => (
                  <motion.span key={n} className="h-full rounded-full" style={{ background: colors[n] ?? "var(--color-violet)", width: `${(p.usd / pmax / p.nodes.length) * 100}%`, originX: 0 }}
                    initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={spring.soft} />
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function UsageCard({ d }: { d: AiTopic }) {
  const colors = useNodeColors(d);
  const pending = isPending(d);
  const models = d.models.slice(0, 4).map((m) => `${m.model.replace(/^claude-/, "")} ${usd(m.usd)}`).join(" · ");
  return (
    <Card id="ai-usage" label="ai // tokens · cost" className="lg:col-span-8" detail={<ModelsDetail d={d} colors={colors} />}
      detailTitle="ai // 按模型 · 按项目"
      aside={<span className="text-[11px] text-faint">点开看模型和项目明细</span>}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Kpi label={pending ? "今天 · 等待采集" : "今天"} value={pending ? null : d.sum.today} fmt={usdNum} glow />
        <Kpi label="近 7 天" value={d.sum.week} fmt={usdNum} />
        <Kpi label="近 30 天" value={d.sum.days30} fmt={usdNum} />
        <Kpi label="30 天 token" value={d.sum.tokens30} fmt={tok} />
      </div>
      <div className="label mt-1">每天花费 · 近 30 天（悬停看明细）</div>
      <DailyBars d={d} colors={colors} />
      <MachineTable d={d} colors={colors} />
      {models && <p className="text-[11px] text-faint">30 天按模型：{models}</p>}
      <p className="text-[11px] leading-relaxed text-faint">
        按 API 标价折算，含缓存读写；订阅账号实际不按此收费。日期按纽约时间。pve01 每 10 分钟采集一次，页面实时推送，最多晚 10 分钟左右。
      </p>
    </Card>
  );
}

export function ActivityCard({ d }: { d: AiTopic }) {
  const pending = isPending(d);
  const t = d.activity.today ?? {}, w = d.activity.week ?? {};
  const sess = (x: typeof t) => (x.claude_sessions ?? 0) + (x.codex_sessions ?? 0);
  const tiles: [string, number, number, string?][] = [
    ["新会话", sess(t), sess(w), `今天 Claude ${t.claude_sessions ?? 0} · Codex ${t.codex_sessions ?? 0}\n7 天 Claude ${w.claude_sessions ?? 0} · Codex ${w.codex_sessions ?? 0}\n按会话开始的那天计，不含子 agent：昨天开始、今天还在用的会话不算今天的新会话`],
    ["提示（人输入）", t.prompts ?? 0, w.prompts ?? 0],
    ["工具调用", t.tool_calls ?? 0, w.tool_calls ?? 0],
    ["子 agent", t.subagents ?? 0, w.subagents ?? 0],
  ];
  return (
    <Card id="ai-activity" label="ai // today" className="lg:col-span-4"
      aside={<span className="num text-[11px] text-faint">纽约时间 · 最后采集 {d.collected ? nyTime(d.collected) : "—"}</span>}>
      {pending && <div className="rounded-md bg-amber/10 px-2 py-1 text-[11px] text-amber">新的一天还没采集，最多 10 分钟</div>}
      <div className="grid grid-cols-2 gap-2">
        {tiles.map(([label, today, week, tip], i) => (
          <motion.div key={label} className="inner px-3 py-2.5" title={tip}
            initial={{ opacity: 0, scale: 0.94 }} animate={{ opacity: 1, scale: 1 }} transition={{ ...spring.bouncy, delay: 0.1 + i * 0.06 }}>
            <div className="glow text-[24px] leading-tight font-semibold text-blue">
              {pending ? <span className="num">—</span> : <Num value={today} format={(v) => Math.round(v).toLocaleString()} />}
            </div>
            <div className="truncate text-[11px] text-faint">{label}</div>
            <div className="num mt-1 text-[11px] text-muted">7 天 {week.toLocaleString()}</div>
          </motion.div>
        ))}
      </div>
    </Card>
  );
}

const TOOL_NAMES: Record<string, string> = { claude: "Claude", codex: "Codex", antigravity: "Antigravity" };
const toolName = (tool: string) => TOOL_NAMES[tool] ?? tool;

function QuotaBar({ used }: { used: number }) {
  const f = Math.min(1, used / 100);
  const color = f >= 0.8 ? "var(--color-red)" : f >= 0.5 ? "var(--color-amber)" : "var(--color-violet)";
  return (
    <div className="flex gap-[3px]">
      {Array.from({ length: 20 }, (_, i) => (
        <motion.span key={i} className="h-2 flex-1 rounded-[2px]"
          style={{ background: i < Math.round(f * 20) ? color : "rgb(255 255 255 / .07)" }}
          initial={{ scaleY: 0 }} animate={{ scaleY: 1 }} transition={{ ...spring.bouncy, delay: 0.1 + i * 0.015 }} />
      ))}
    </div>
  );
}

export function QuotaCard({ d }: { d: AiTopic }) {
  return (
    <Card id="ai-quota" label="ai // quota" className="lg:col-span-4" aside={<span className="text-[11px] text-faint">订阅额度（已用）</span>}>
      {d.limits.length === 0 && <div className="text-[12px] text-faint">$ 还没有读到额度（需要状态栏上报）</div>}
      <div className="flex flex-col gap-3">
        {d.limits.map((l) => (
          <div key={l.tool} className="inner px-3 py-2.5" title={`${toolName(l.tool)}：${l.node} 上 ${ago(l.at)}读取`}>
            <div className="mb-2 flex items-baseline justify-between">
              <span className="text-[14px] text-blue">{toolName(l.tool)}</span>
              <span className="num text-[10px] text-faint">{l.node} · {ago(l.at)}</span>
            </div>
            {(["5h", "week"] as const).map((k) => {
              const x = l.windows[k];
              return (
                <div key={k} className="mt-1.5 grid grid-cols-[28px_minmax(0,1fr)_54px] items-center gap-2 text-[12px]">
                  <span className="text-faint">{k === "5h" ? "5h" : "周"}</span>
                  {x ? <QuotaBar used={x.reset_passed ? 0 : x.used} /> : <span className="h-2 rounded bg-white/[0.04]" />}
                  <span className="num text-right" title={x ? (x.reset_passed ? "读数之后已重置，按 0 显示" : `重置于 ${new Date(x.resets * 1000).toLocaleString("zh-CN")}`) : ""}>
                    {x ? `${(x.reset_passed ? 0 : x.used).toFixed(1)}%` : "—"}
                  </span>
                </div>
              );
            })}
            {Object.values(l.windows).some((x) => !x.reset_passed) && (
              <div className="num mt-2 text-[10px] text-faint">
                周额度重置于 {l.windows.week ? new Date(l.windows.week.resets * 1000).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "—"}
              </div>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}

export function ProjectsCard({ d }: { d: AiTopic }) {
  const colors = useNodeColors(d);
  const pmax = Math.max(0.01, ...d.projects.map((p) => p.usd));
  return (
    <Card id="ai-projects" label="ai // projects · 30d" className="lg:col-span-6">
      <div className="flex flex-col gap-2.5">
        {d.projects.map((p, i) => (
          <div key={p.project} className="grid grid-cols-[minmax(0,150px)_minmax(0,1fr)_76px] items-center gap-3 text-[13px]" title={`${p.project}\n机器：${p.nodes.join(", ")}`}>
            <span className="truncate text-ink">{p.project}</span>
            <div className="h-2 overflow-hidden rounded-full bg-white/[0.05]">
              <motion.div className="h-full rounded-full" style={{ originX: 0, width: `${(p.usd / pmax) * 100}%`, background: `linear-gradient(90deg, ${colors[p.nodes[0]] ?? "#8771f6"}, #759eff)` }}
                initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ ...spring.soft, delay: 0.1 + i * 0.05 }} />
            </div>
            <span className="num text-right">{usd(p.usd)}</span>
          </div>
        ))}
      </div>
    </Card>
  );
}

export function OrcaCard({ d }: { d: AiTopic }) {
  const tot = d.orca.reduce((a, o) => {
    const t = o.tasks ?? {};
    a.agents += o.agents || 0; a.prs += o.prs || 0; a.seconds += o.seconds || 0; a.runs += o.runs || 0;
    a.done += t.completed || 0; a.failed += t.failed || 0;
    a.open += (t.pending || 0) + (t.ready || 0) + (t.dispatched || 0) + (t.blocked || 0);
    return a;
  }, { agents: 0, prs: 0, seconds: 0, runs: 0, done: 0, failed: 0, open: 0 });
  const smax = Math.max(1, ...d.orca.map((o) => o.seconds || 0));
  const stats: [string, number, (v: number) => string][] = [
    ["启动的 agent", tot.agents, (v) => Math.round(v).toLocaleString()],
    ["agent 运行时长", tot.seconds / 3600, (v) => `${v.toFixed(1)} h`],
    ["PR", tot.prs, (v) => String(Math.round(v))],
    ["编排运行", tot.runs, (v) => String(Math.round(v))],
  ];
  return (
    <Card id="ai-orca" label="orca // fleet · 累计" className="lg:col-span-6"
      aside={<span className="num text-[11px]"><span className="text-green">{tot.done} ✓</span> <span className="text-red">{tot.failed} ✗</span> <span className="text-faint">· 进行中 {tot.open}</span></span>}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {stats.map(([label, v, f]) => (
          <div key={label} className="inner min-w-0 px-3 py-2">
            <div className="glow truncate text-[20px] font-semibold text-violet"><Num value={v} format={f} /></div>
            <div className="truncate text-[11px] text-faint">{label}</div>
          </div>
        ))}
      </div>
      <div className="flex flex-col gap-1.5">
        {d.orca.map((o) => (
          <div key={o.node} className="grid grid-cols-[56px_minmax(0,1fr)_minmax(0,150px)] items-center gap-2 text-[12px] sm:grid-cols-[72px_minmax(0,1fr)_190px] sm:gap-3">
            <span className="truncate text-ink">{o.node}</span>
            <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.05]">
              <motion.div className="h-full rounded-full bg-gradient-to-r from-violet to-pink" style={{ originX: 0, width: `${((o.seconds || 0) / smax) * 100}%` }}
                initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={spring.soft} />
            </div>
            <span className="num truncate text-right text-[11px] text-muted">
              {Math.round(o.agents || 0)} agent · {((o.seconds || 0) / 3600).toFixed(1)} h · PR {Math.round(o.prs || 0)}
            </span>
          </div>
        ))}
      </div>
    </Card>
  );
}
