// 信用卡: credit-card benefits from Financial Brain (mch-brain; homelab develop.md 29). This month's
// amount, used and left per benefit (split into recorded by hand and matched statement credits),
// each card's annual fee, how many statement credits wait for review, what runs out within a week,
// earlier months, and recording a usage (passed on to Financial Brain's API). Topic "cards"
// (backend/cards.py). 消费提醒: Financial Brain's spend alerts (GET /api/cards/spend-alerts), with
// 忽略 / 不可疑 in admin mode.
import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { Card } from "../components/Card";
import { Num } from "../components/Num";
import { useAdmin } from "../lib/admin";
import { spring } from "../lib/motion";
import { useTopic } from "../lib/stream";
import type { CardBenefit, CardsTopic, CreditCard, SpendAlert, SpendAlertKind, SpendAlerts } from "../lib/types";

export const money = (cents: number) => `${cents < 0 ? "-" : ""}$${(Math.abs(cents) / 100).toLocaleString("en-US", { minimumFractionDigits: cents % 100 ? 2 : 0, maximumFractionDigits: 2 })}`;
const maybe = (cents: number | null | undefined) => (cents == null ? "—" : money(cents));
const FB_BENEFITS = "https://quant.dev.example.com/benefits";
const FB_SPEND_ALERTS = "https://quant.dev.example.com/spend-alerts";
const CYCLE: Record<string, string> = { monthly: "每月", quarterly: "每季", semiannual: "每半年", annual: "每年", yearly: "每年", calendar_year: "每年" };
const ym = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
const shift = (m: string, by: number) => { const [y, mo] = m.split("-").map(Number); return ym(new Date(y, mo - 1 + by, 1)); };

function Bar({ used, amount }: { used: number; amount: number }) {
  const f = amount ? Math.min(1, used / amount) : 0;
  return (
    <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
      <motion.div className="h-full rounded-full" style={{ originX: 0, width: `${f * 100}%`, background: f >= 1 ? "var(--color-green)" : "var(--color-violet)" }}
        initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={spring.soft} />
    </div>
  );
}

function UseForm({ b, onDone }: { b: CardBenefit; onDone: () => void }) {
  const today = new Date().toISOString().slice(0, 10);
  const [amount, setAmount] = useState((b.remaining / 100).toFixed(2));
  const [day, setDay] = useState(today);
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const r = await fetch("/api/cards/usage", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" },
        body: JSON.stringify({ benefit_id: b.id, amount: Math.round(parseFloat(amount) * 100), used_on: day, note }),
      });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) onDone(); else setErr(j.error || "失败");
    } catch { setErr("网络错误"); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit} className="inner mt-1 flex flex-wrap items-center gap-2 px-3 py-2 text-[12px]">
      <span className="text-faint">金额 $</span>
      <input value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" className="num w-20 rounded bg-white/[0.05] px-2 py-1 text-ink outline-none focus:ring-1 focus:ring-violet" />
      <input type="date" value={day} max={today} onChange={(e) => setDay(e.target.value)} className="num rounded bg-white/[0.05] px-2 py-1 text-ink outline-none focus:ring-1 focus:ring-violet" />
      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="备注（可选）" className="min-w-0 flex-1 rounded bg-white/[0.05] px-2 py-1 text-ink outline-none placeholder:text-faint focus:ring-1 focus:ring-violet" />
      <button type="submit" disabled={busy} className="chip text-ink">{busy ? "…" : "登记"}</button>
      {err && <span className="w-full text-red">{err}</span>}
    </form>
  );
}

function CardBlock({ c, editable, onChanged }: { c: CreditCard; editable: boolean; onChanged: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Card id={`cc-${c.id}`} label={`${c.issuer ? c.issuer + " · " : ""}${c.name}`} className="lg:col-span-6"
      aside={<span className="num text-[11px] text-faint">剩 <span className={c.remaining ? "text-ink" : ""}>{money(c.remaining)}</span> / {money(c.amount)}</span>}>
      <div className="num -mt-1 text-[11px] text-faint" data-fee>年费 <span className="text-muted">{maybe(c.annual_fee)}</span> · 上次入账 <span className="text-muted">{c.last_fee_posted_on ?? "—"}</span></div>
      {c.benefits.length === 0 ? <p className="text-[12px] text-faint">这张卡还没有登记权益</p> : (
        <div className="flex flex-col gap-3">
          {c.benefits.map((b) => (
            <div key={b.id} className="flex flex-col gap-1">
              <div className="flex items-baseline gap-2 text-[12.5px]">
                <span className="truncate text-ink">{b.name}</span>
                <span className="text-[10.5px] text-faint">{CYCLE[b.cycle] ?? b.cycle}</span>
                {b.over_amount && <span className="shrink-0 rounded border border-amber/40 px-1 text-[10px] text-amber" title="用的比额度多，额度可能已经变了">超出额度</span>}
                <span className="num ml-auto shrink-0 text-[11px] text-muted">已用 {money(b.used)} / {money(b.amount)}</span>
              </div>
              <Bar used={b.used} amount={b.amount} />
              {(b.used_manual != null || b.used_auto != null) && (
                <div className="num text-[10.5px] text-faint" data-split>手动 {maybe(b.used_manual)} · 账单 {maybe(b.used_auto)}</div>
              )}
              <div className="flex items-center gap-2 text-[10.5px] whitespace-nowrap text-faint">
                <span>{b.remaining ? `还剩 ${money(b.remaining)}` : "已用完"}</span>
                {b.period_end && <span className={b.remaining && b.days_left != null && b.days_left <= 7 ? "text-amber" : ""}>
                  · {b.period_end} 到期{b.days_left != null && b.days_left >= 0 ? `（${b.days_left} 天）` : ""}</span>}
                {editable && b.remaining > 0 && (
                  <button type="button" className="hit ml-auto text-violet hover:underline" onClick={() => setOpen(open === b.id ? null : b.id)}>
                    {open === b.id ? "取消" : "登记使用"}
                  </button>
                )}
              </div>
              {b.note && <div className="truncate text-[10.5px] text-faint/80" title={b.note}>{b.note}</div>}
              {open === b.id && <UseForm b={b} onDone={() => { setOpen(null); onChanged(); }} />}
              {b.postings.length > 0 && (
                <div className="flex flex-wrap gap-x-3 text-[10.5px] text-faint">
                  {b.postings.map((p) => (
                    <span key={p.id} className="num" title={p.description}>
                      账单 {(p.transaction_date ?? p.posted_date ?? "").slice(5)} <span className={p.amount < 0 ? "text-red" : ""}>{money(p.amount)}</span>
                    </span>
                  ))}
                </div>
              )}
              {b.usages.length > 0 && (
                <div className="flex flex-wrap gap-x-3 text-[10.5px] text-faint">
                  {b.usages.map((u) => <span key={u.id} className="num">{u.used_on.slice(5)} {money(u.amount)}{u.note ? ` ${u.note}` : ""}</span>)}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

const ALERT_KINDS: [SpendAlertKind, string][] = [["subscription", "订阅与涨价"], ["fee", "手续费与利息"], ["anomaly", "重复与异常扣款"], ["wrong_card", "刷错卡"]];
const SEVERITY: Record<string, [string, string]> = { high: ["高", "border-red/40 text-red"], medium: ["中", "border-amber/40 text-amber"], low: ["低", "border-white/10 text-faint"] };
const RULE: Record<string, string> = {
  new_subscription: "新订阅", price_increase: "订阅涨价", trial_conversion: "试用转成付费", unused_subscription: "订阅可能没在用",
  foreign_transaction_fee: "外币交易手续费", interest_charge: "利息", late_fee: "逾期费", cash_advance_fee: "预借现金手续费",
  balance_transfer_fee: "余额转移手续费", other_bank_fee: "其他银行费用", annual_fee_not_recovered: "年费没赚回来",
  duplicate_charge: "重复扣款", unusual_amount: "金额异常", new_foreign_merchant: "新的境外商户", wrong_card: "换张卡回报更多",
};
const cardOf = (a: SpendAlert) => a.card_name ?? ([a.account_name, a.account_mask && `…${a.account_mask}`].filter(Boolean).join(" ") || "未关联的卡");

function SpendAlertsBlock() {
  const { unlocked } = useAdmin();
  const [d, setD] = useState<SpendAlerts | { error: string } | null>(null);
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    fetch("/api/cards/spend-alerts")
      .then(async (r) => { const j = await r.json().catch(() => ({})); return r.ok && j.ok ? j : { error: j.error || `读不到（HTTP ${r.status}）` }; })
      .then((j) => alive && setD(j))
      .catch(() => alive && setD({ error: "网络错误" }));
    return () => { alive = false; };
  }, [tick]);
  const act = async (a: SpendAlert, status: "dismissed" | "not_suspicious") => {
    setBusy(a.id);
    setErr(null);
    try {
      const r = await fetch(`/api/cards/spend-alerts/${a.id}/status`, {
        method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" }, body: JSON.stringify({ status }),
      });
      const j = await r.json().catch(() => ({}));
      if (!(r.ok && j.ok)) setErr(`${a.merchant ?? "这条提醒"}：${j.error || `失败（HTTP ${r.status}）`}`);
    } catch { setErr("网络错误"); } finally { setBusy(null); setTick((x) => x + 1); }  // refresh either way: it may have changed meanwhile
  };
  const on = d && "enabled" in d && d.enabled ? d : null;
  return (
    <Card id="cc-spend-alerts" label="消费提醒 // Financial Brain" className="lg:col-span-12"
      aside={<a className="hit text-[11px] text-violet hover:underline" href={FB_SPEND_ALERTS} target="_blank" rel="noreferrer">查看全部 ↗</a>}>
      {!d ? <div className="h-[72px] animate-pulse rounded-md bg-white/[0.03]" />
        : "error" in d ? <p className="text-[12px] text-amber" data-spend-error>{d.error}</p>
        : !on ? <p className="text-[12px] text-faint" data-spend-off>消费提醒尚未启用（需要 Plaid 连接真实银行）</p> : (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
            <div className="num text-[13px] text-muted">
              每月大约可省 <span className="glow text-[18px] font-semibold text-violet">{money(on.monthly_savings)}</span>
              {on.one_time > 0 && <span className="text-faint">，另可追回 {money(on.one_time)}</span>}
            </div>
            <div className="flex flex-wrap gap-2">
              {ALERT_KINDS.map(([k, label]) => (
                <span key={k} className="inner flex items-center gap-1.5 px-2.5 py-1 text-[12px]" data-kind={k}>
                  <span className="text-muted">{label}</span>
                  <span className={`num ${on.open[k] ? "text-amber" : "text-faint"}`}>{on.open[k] ?? 0}</span>
                </span>
              ))}
            </div>
          </div>
          {on.alerts.length === 0 ? <p className="text-[12px] text-faint" data-spend-empty>暂无待处理提醒</p> : (
            <div className="flex flex-col gap-2">
              {on.alerts.map((a) => {
                const [sev, tone] = SEVERITY[a.severity] ?? SEVERITY.low;
                return (
                  <div key={a.id} className="inner flex flex-col gap-1 px-3 py-2 text-[12.5px]" data-alert={a.id}>
                    <div className="flex items-baseline gap-2">
                      <span className={`shrink-0 rounded border px-1 text-[10px] ${tone}`}>{sev}</span>
                      <span className="truncate text-ink">{a.merchant ?? "（无商户）"}</span>
                      <span className="num shrink-0 text-[11px] text-faint">{a.occurred_on ?? ""}</span>
                      <span className="num ml-auto shrink-0 text-ink">{money(a.amount)}</span>
                    </div>
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-faint">
                      <span className="truncate">{cardOf(a)}</span>
                      <span>·</span>
                      <span className="text-muted" title={a.explanation}>{RULE[a.rule] ?? a.explanation}</span>
                      {a.monthly_savings > 0 && <span className="num text-green">每月省 {money(a.monthly_savings)}</span>}
                      <span className="ml-auto flex gap-2">
                        {([["dismissed", "忽略"], ["not_suspicious", "不可疑"]] as const).map(([st, label]) => (
                          <button key={st} type="button" className="hit rounded-md border border-white/10 px-2 py-0.5 text-[11px] text-muted hover:bg-white/5 hover:text-ink disabled:opacity-40" disabled={!unlocked || busy != null}
                            title={unlocked ? undefined : "需要先进入管理员模式"} onClick={() => act(a, st)}>
                            {busy === a.id ? "…" : label}
                          </button>
                        ))}
                      </span>
                    </div>
                  </div>
                );
              })}
              {on.open_total > on.alerts.length && (
                <a className="hit text-[11px] text-faint hover:text-ink" href={FB_SPEND_ALERTS} target="_blank" rel="noreferrer">还有 {on.open_total - on.alerts.length} 条，查看全部 ↗</a>
              )}
            </div>
          )}
          {err && <p className="text-[12px] text-red">{err}</p>}
        </div>
      )}
    </Card>
  );
}

export default function Cards({ tab }: { tab: string }) {
  const live = useTopic<CardsTopic>("cards");
  const [month, setMonth] = useState<string | null>(null);  // null = this month (live topic)
  const [past, setPast] = useState<CardsTopic | null | "error">(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!month) return;
    let alive = true;
    setPast(null);
    fetch(`/api/cards/month/${month}`).then((r) => r.json()).then((j) => alive && setPast(j.ok ? j : "error")).catch(() => alive && setPast("error"));
    return () => { alive = false; };
  }, [month, tick]);
  if (tab === "alerts") return <SpendAlertsBlock />;
  const d = month ? (past === "error" ? null : past) : live;
  const current = live?.month ?? ym(new Date());
  const shown = month ?? current;
  if (!month && !live) return <div className="rise grid gap-4"><div className="card h-[320px] animate-pulse" /></div>;
  if (!month && live && !live.ok) {
    return <div className="card mt-2 flex min-h-[140px] flex-col items-center justify-center gap-2 p-5 text-center">
      <span className="num text-[12px] text-faint">$ Financial Brain 暂时连不上</span>
      <span className="text-[11.5px] text-faint">它正在从笔记本迁到集群（quant.dev.example.com）；迁好之后这里会自动显示。</span>
    </div>;
  }
  const t = d?.totals;
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      <div className="flex flex-wrap items-center gap-2 lg:col-span-12">
        <button type="button" aria-label="上个月" className="rounded-md border border-white/10 px-2.5 py-1 text-[12px] text-muted hover:bg-white/5 hover:text-ink disabled:opacity-30" onClick={() => setMonth(shift(shown, -1))}>←</button>
        <span className="num text-[14px] text-ink">{shown}</span>
        <button type="button" aria-label="下个月" className="rounded-md border border-white/10 px-2.5 py-1 text-[12px] text-muted hover:bg-white/5 hover:text-ink disabled:opacity-30" disabled={shown >= current} onClick={() => { const n = shift(shown, 1); setMonth(n >= current ? null : n); }}>→</button>
        {month && <button type="button" className="rounded-md border border-white/10 px-2.5 py-1 text-[12px] text-muted hover:bg-white/5 hover:text-ink disabled:opacity-30" onClick={() => setMonth(null)}>本月</button>}
        {!month && live?.pending != null && (
          <a className={`btn ml-auto ${live.pending ? "text-amber" : ""}`} href={FB_BENEFITS} target="_blank" rel="noreferrer" data-pending>{live.pending} 笔 credit 待确认</a>
        )}
        <a className={`rounded-md border border-white/10 px-2.5 py-1 text-[12px] text-muted hover:bg-white/5 hover:text-ink disabled:opacity-30 ${!month && live?.pending != null ? "" : "ml-auto"}`} href={FB_BENEFITS} target="_blank" rel="noreferrer">在 Financial Brain 里管理 ↗</a>
      </div>
      {past === "error" && month ? <div className="card flex min-h-[120px] items-center justify-center p-5 text-[12px] text-faint lg:col-span-12">{month} 的数据读不到</div>
        : !d ? <div className="card h-[200px] animate-pulse lg:col-span-12" /> : (
        <>
          {tab === "overview" && <>
            <div className="grid grid-cols-3 gap-3 lg:col-span-12">
              {([["本期总额度", t!.amount], ["已用", t!.used], ["还剩", t!.remaining]] as [string, number][]).map(([label, v]) => (
                <div key={label} className="card flex min-w-0 flex-col gap-1 px-4 py-3">
                  <div className="glow truncate text-[20px] font-semibold text-violet"><Num value={v / 100} format={(x) => money(Math.round(x * 100))} /></div>
                  <div className="text-[11px] text-faint">{label}</div>
                </div>
              ))}
            </div>
            {!month && d.expiring.length > 0 && (
              <Card id="cc-expiring" label="expiring // 7 天内到期还没用完" className="lg:col-span-12">
                <div className="flex flex-col gap-1.5">
                  {d.expiring.map((b) => (
                    <div key={b.id} className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-3 text-[12.5px]">
                      <span className="truncate"><span className="text-ink">{b.name}</span><span className="text-faint"> · {b.card}</span></span>
                      <span className="num text-amber">{b.days_left === 0 ? "今天到期" : `${b.days_left} 天`}</span>
                      <span className="num text-ink">{money(b.remaining)}</span>
                    </div>
                  ))}
                </div>
              </Card>
            )}
          </>}
          {tab === "benefits" && <>
            {d.cards.filter((c) => c.benefits.length).map((c) => <CardBlock key={c.id} c={c} editable={!month} onChanged={() => setTick((x) => x + 1)} />)}
            {d.cards.some((c) => !c.benefits.length) && (
              <div className="text-[11.5px] text-faint lg:col-span-12">
                还没登记权益的卡：{d.cards.filter((c) => !c.benefits.length).map((c) => c.name).join("、")}
              </div>
            )}
          </>}
        </>
      )}
    </div>
  );
}
