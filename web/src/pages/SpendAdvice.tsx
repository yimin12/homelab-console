// 消费建议: the monthly spending advice from Financial Brain (mch-brain docs/spend-advice.md). Once a
// month homelab-agents has Claude read up to three years of card spending, summed per month, category and
// merchant, and suggest what to cut. Shown here: the headline numbers, every cut with its monthly saving,
// target budgets per category, observations and questions, spending per month (live from the stored
// transactions) and which card's data reaches back how far. Admin mode only (GET /api/cards/spend-advice).
import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import { Card } from "../components/Card";
import { Num } from "../components/Num";
import { spring } from "../lib/motion";
import type { SpendAdvice as Advice, SpendAdviceCategory, SpendAdviceCut } from "../lib/types";
import { money } from "./Cards";

const CATEGORY: Record<SpendAdviceCategory, string> = {
  dining: "餐饮", groceries: "超市", shopping: "购物", travel: "旅行", transport: "交通", housing_utilities: "住房水电",
  services: "服务", health: "医疗", entertainment: "娱乐", personal_care: "个人护理", education: "教育",
  gifts_donations: "礼物捐赠", government: "政府税费", home: "家居", other: "其他",
};
const ACTION: Record<SpendAdviceCut["action"], string> = {
  cancel: "取消", reduce: "减少", replace: "替换", avoid_fee: "避免费用", negotiate: "谈价", switch_card: "换卡",
};
const CONFIDENCE: Record<SpendAdviceCut["confidence"], [string, string]> = {
  high: ["把握大", "text-green"], medium: ["估计", "text-amber"], low: ["待确认", "text-faint"],
};
const date = (iso: string | null) => (iso ? iso.slice(0, 10) : "—");
const perMonth = (cents: number) => `${money(cents)}/月`;

function Stat({ label, cents, tone = "text-violet", hint }: { label: string; cents: number; tone?: string; hint?: string }) {
  return (
    <div className="card flex min-w-0 flex-col gap-1 px-4 py-3">
      {/* Whole dollars: three of these share a phone's width. */}
      <div className={`glow truncate text-[16px] font-semibold sm:text-[20px] ${tone}`}><Num value={cents / 100} format={(x) => money(Math.round(x) * 100)} /></div>
      <div className="text-[11px] text-faint">{label}{hint && <span className="text-faint/70"> · {hint}</span>}</div>
    </div>
  );
}

// Spending per month as bars; the last 12 months bright, earlier ones dim. Hover shows the month.
function Months({ months }: { months: { month: string; spend_cents: number }[] }) {
  const max = Math.max(1, ...months.map((m) => m.spend_cents));
  const cut = months.length - 12;
  return (
    <div className="flex h-[120px] items-end gap-[3px]" role="img" aria-label="每月消费">
      {months.map((m, i) => (
        <div key={m.month} className="group relative flex h-full min-w-0 flex-1 items-end" title={`${m.month} · ${money(m.spend_cents)}`}>
          <motion.div className="w-full rounded-t-[3px]" style={{ height: `${(m.spend_cents / max) * 100}%`, originY: 1,
            background: i >= cut ? "var(--color-violet)" : "color-mix(in oklab, var(--color-violet) 35%, transparent)" }}
            initial={{ scaleY: 0 }} animate={{ scaleY: 1 }} transition={spring.soft} />
        </div>
      ))}
    </div>
  );
}

function CutRow({ c }: { c: SpendAdviceCut }) {
  const [open, setOpen] = useState(false);
  const [conf, tone] = CONFIDENCE[c.confidence];
  return (
    <div className="inner flex flex-col gap-1 px-3 py-2">
      <button type="button" className="hit grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3 text-left text-[12.5px]" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <span className="min-w-0">
          <span className="mr-2 rounded-full border border-white/10 px-1.5 py-[1px] text-[10.5px] text-muted">{ACTION[c.action]}</span>
          <span className="text-ink">{c.title}</span>
          <span className="text-faint"> · {CATEGORY[c.category]}</span>
          <span className={`ml-2 text-[11px] ${tone}`}>{conf}</span>
        </span>
        <span className="num whitespace-nowrap text-green">省 {perMonth(c.monthly_savings_cents)}</span>
      </button>
      {open && (
        <div className="grid gap-1 pl-1 text-[12px] text-muted">
          <div><span className="text-faint">现在：</span>{perMonth(c.current_monthly_cents)}{c.merchant && <span className="text-faint"> · {c.merchant}</span>}</div>
          <div><span className="text-faint">为什么：</span>{c.reason}</div>
          <div><span className="text-faint">怎么做：</span><span className="text-ink">{c.how}</span></div>
        </div>
      )}
    </div>
  );
}

function BudgetRow({ b, trend }: { b: { category: SpendAdviceCategory; current_monthly_cents: number; target_monthly_cents: number; note: string }; trend?: { last12_monthly_cents: number; prev12_monthly_cents: number } }) {
  const f = b.current_monthly_cents ? Math.min(1, b.target_monthly_cents / b.current_monthly_cents) : 1;
  const change = trend && trend.prev12_monthly_cents > 0 ? Math.round((trend.last12_monthly_cents / trend.prev12_monthly_cents - 1) * 100) : null;
  return (
    <div className="grid gap-1 text-[12.5px]">
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-3">
        <span className="truncate text-ink">{CATEGORY[b.category]}
          {change != null && <span className={`ml-2 text-[11px] ${change > 0 ? "text-amber" : "text-faint"}`}>比前一年 {change > 0 ? "+" : ""}{change}%</span>}
        </span>
        <span className="num whitespace-nowrap"><span className="text-faint">{money(b.current_monthly_cents)} → </span><span className="text-ink">{perMonth(b.target_monthly_cents)}</span></span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
        <motion.div className="h-full rounded-full bg-violet" style={{ width: `${f * 100}%`, originX: 0 }} initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={spring.soft} />
      </div>
      {b.note && <div className="text-[11.5px] text-faint">{b.note}</div>}
    </div>
  );
}

export default function SpendAdvice({ tab }: { tab: string }) {
  const [d, setD] = useState<Advice | { ok: false; error: string } | null>(null);
  useEffect(() => {
    let alive = true;
    fetch("/api/cards/spend-advice").then((r) => r.json()).then((j) => alive && setD(j)).catch(() => alive && setD({ ok: false, error: "网络错误" }));
    return () => { alive = false; };
  }, []);
  const trends = useMemo(() => (d && d.ok && d.enabled ? new Map(d.categories.map((c) => [c.category, c])) : new Map()), [d]);

  if (!d) return <div className="rise grid gap-4"><div className="card h-[320px] animate-pulse" /></div>;
  if (!d.ok || !d.enabled) {
    return <div className="card mt-2 flex min-h-[140px] flex-col items-center justify-center gap-2 p-5 text-center">
      <span className="num text-[12px] text-faint">$ {d.ok ? "Financial Brain 还没有消费建议这个功能" : d.error}</span>
    </div>;
  }
  const r = d.report;
  const saving = r ? r.cuts.reduce((a, c) => a + c.monthly_savings_cents, 0) : 0;
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {tab === "advice" && r && (
        <>
          <div className="grid grid-cols-3 gap-3 lg:col-span-12">
            <Stat label="近 12 个月每月平均" cents={r.current_monthly_cents} />
            <Stat label="目标每月" cents={r.target_monthly_cents} tone="text-ink" />
            <Stat label="全部做到每月可省" cents={saving} tone="text-green" hint={`${r.cuts.length} 项`} />
          </div>
          <Card id="advice-summary" label={`advice // ${date(d.generated_at)} · ${d.model ?? ""}`} className="lg:col-span-12">
            <p className="text-[13px] leading-relaxed text-ink">{r.summary}</p>
            <p className="text-[11px] text-faint">数据 {date(d.period_from)} 至 {date(d.period_to)}。省多少是 Claude 按近 12 个月估的，不是精确数字；点一条看理由和做法。</p>
          </Card>
          <Card id="advice-cuts" label="cuts // 可以砍掉的" className="lg:col-span-12">
            {r.cuts.length ? <div tabIndex={0} role="region" aria-label="削减建议" className="scroll-thin flex max-h-72 flex-col gap-1.5 overflow-y-auto">{r.cuts.map((c, i) => <CutRow key={i} c={c} />)}</div>
              : <p className="text-[12px] text-faint">这次没有找到可以砍的。</p>}
          </Card>
          {(r.observations.length > 0 || r.questions.length > 0) && (
            <Card id="advice-notes" label="notes // 发现和要你确认的" className="lg:col-span-12">
              <div className="grid gap-4 text-[12.5px] md:grid-cols-2">
                {r.observations.length > 0 && <ul className="flex list-disc flex-col gap-1 pl-4 text-muted">{r.observations.map((o, i) => <li key={i}>{o}</li>)}</ul>}
                {r.questions.length > 0 && <ul className="flex list-disc flex-col gap-1 pl-4 text-amber">{r.questions.map((q, i) => <li key={i}>{q}</li>)}</ul>}
              </div>
            </Card>
          )}
        </>
      )}
      {tab === "budget" && r && (
        <Card id="advice-budgets" label="budget // 每月预算" className="lg:col-span-12">
          <div className="grid gap-3 md:grid-cols-2">
            {r.budgets.map((b, i) => <BudgetRow key={i} b={b} trend={trends.get(b.category)} />)}
          </div>
        </Card>
      )}
      {tab !== "monthly" && !r && (
        <div className="card flex min-h-[120px] flex-col items-center justify-center gap-1 p-5 text-center lg:col-span-12">
          <span className="num text-[12px] text-faint">$ 还没有建议</span>
          <span className="text-[11.5px] text-faint">homelab-agents 每月 1 号生成一次；第一份会在功能上线后自动生成。</span>
        </div>
      )}
      {tab === "monthly" && <Card id="advice-months" label={`spend // 每月消费 · ${d.coverage.months} 个月`} className="lg:col-span-12">
        {d.months.length ? <Months months={d.months} /> : <p className="text-[12px] text-faint">还没有交易数据。</p>}
        <div className="flex flex-col gap-1 text-[11.5px] text-faint">
          {d.coverage.cards.map((c, i) => (
            <div key={i} className="flex flex-wrap justify-between gap-x-3">
              <span className="text-muted">{c.card}</span>
              <span className="num">
                {c.statement_from && <>对账单 {c.statement_from} 起 · </>}
                {c.plaid_from ? <>Plaid {c.plaid_from} 起</> : "没有 Plaid"} · {c.purchases} 笔
              </span>
            </div>
          ))}
          <span>要补更早的数据：在 Financial Brain 的卡片页导入发卡行的交易 CSV（目前支持 Amex 和 Chase）。</span>
        </div>
      </Card>}
    </div>
  );
}
