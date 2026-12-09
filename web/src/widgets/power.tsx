// 资源 page 电量 card: what the homelab draws now, kWh per day, and where power goes without work.
// Topic "power" (backend/power.py). There is no wall meter: a machine's watts are estimated from its
// CPU use (估算), only the GPU part is measured by nvidia-smi (实测).
import { motion } from "motion/react";
import { Card } from "../components/Card";
import { Num } from "../components/Num";
import { spring } from "../lib/motion";
import type { PowerTopic } from "../lib/types";
import { C, PALETTE, Problem } from "./infra/kit";

const kwh = (v: number) => `${v < 10 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : Math.round(v)} kWh`;

function money(d: PowerTopic, k: number) {
  if (!d.price) return null;
  const v = k * d.price.per_kwh;
  return `${d.price.currency}${v < 10 ? v.toFixed(2) : Math.round(v)}`;
}

const md = (iso: string) => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`;

// 预估: what the homelab costs a month at the last 7 days' pace, and its share of the household bill.
function Estimate({ d }: { d: PowerTopic }) {
  const e = d.estimate, p = d.price;
  if (!e || !p) return null;
  const b = p.bill;
  return (
    <div className="inner flex flex-col gap-1 px-3 py-2">
      <div className="flex items-baseline justify-between gap-2 text-[12px]" title={`最近 7 天平均每天 ${kwh(e.day_kwh)}，按 30.4 天算`}>
        <span className="text-faint">每月约</span>
        <span className="num truncate text-ink">{kwh(e.month_kwh)}<span className="ml-2 text-violet">{money(d, e.month_kwh)}</span></span>
      </div>
      {b && e.bill_share != null && (
        <div className="flex items-baseline justify-between gap-2 text-[12px]"
          title={`账单 ${md(b.start)}–${md(b.end)}（${b.days} 天）${p.currency}${b.amount} ≈ ${kwh(b.kwh ?? 0)}${b.kwh_estimated ? "（按费率反推）" : ""}；`
            + `homelab 按这期里 Prometheus 还有的 ${e.bill_days_covered} 天折算`}>
          <span className="text-faint">占电费</span>
          <span className="num truncate text-ink">约 {Math.round(e.bill_share * 100)}%
            <span className="ml-2 text-faint">这期 {p.currency}{Math.round(e.bill_share * (b.amount - p.fixed))}/{p.currency}{Math.round(b.amount)}</span>
          </span>
        </div>
      )}
    </div>
  );
}

function PriceNote({ d }: { d: PowerTopic }) {
  const p = d.price;
  if (!p) return null;
  const b = p.bill;
  return (
    <>
      {" "}电价 {p.currency}{p.per_kwh.toFixed(3)}/kWh
      {p.source === "bill" ? "（由账单反推：扣掉固定费后除以用电量）" : ""}{p.note ? `：${p.note}` : ""}
      {p.until ? `，${p.expired ? "已过" : "有效到"} ${p.until}` : ""}。
      {b && b.kwh != null && (
        <>账单 {md(b.start)}–{md(b.end)} 共 {p.currency}{b.amount}，{b.kwh_estimated ? "反推约" : ""} {Math.round(b.kwh)} kWh
          {p.fixed ? `（含 ${p.currency}${p.fixed} 固定费，平均 ${p.currency}${b.avg_per_kwh?.toFixed(3)}/kWh）` : ""}。</>
      )}
      费用只算用电部分，固定费不随 homelab 变化。
    </>
  );
}

function Machines({ d, color }: { d: PowerTopic; color: (n: string) => string }) {
  const max = Math.max(1, ...d.now.machines.map((m) => m.w));
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex items-center justify-between text-[11px] text-faint">
        <span>每台机器现在</span>
        <span className="flex items-center gap-3">
          <span className="flex items-center gap-1"><i className="inline-block h-1.5 w-3 rounded-full bg-violet/70" />整机估算</span>
          <span className="flex items-center gap-1"><i className="inline-block h-1.5 w-3 rounded-full bg-green" />显卡实测</span>
        </span>
      </div>
      {d.now.machines.map((m, i) => {
        const off = m.state !== "online";
        return (
          <div key={m.name} className="grid grid-cols-[112px_minmax(0,1fr)_52px] items-center gap-2 text-[12px]" title={m.note}>
            <span className="flex min-w-0 items-center gap-1.5">
              <i className="inline-block h-2 w-2 shrink-0 rounded-full" style={{ background: off ? "var(--color-faint)" : color(m.name) }} />
              <span className={`truncate ${off ? "text-faint" : "text-ink"}`}>{m.name}</span>
            </span>
            <div className="flex h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
              {!off && (
                <motion.div className="flex h-full" style={{ width: `${(m.w / max) * 100}%`, originX: 0 }}
                  initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ ...spring.soft, delay: i * 0.03 }}>
                  <div className="h-full bg-violet/70" style={{ width: `${(m.est_w / Math.max(m.w, 0.1)) * 100}%` }} />
                  <div className="h-full bg-green" style={{ width: `${(m.gpu_w / Math.max(m.w, 0.1)) * 100}%` }} />
                </motion.div>
              )}
            </div>
            <span className={`num text-right ${off ? "text-faint" : "text-muted"}`}>{off ? "关机" : `${Math.round(m.w)} W`}</span>
          </div>
        );
      })}
    </div>
  );
}

function Days({ d, color }: { d: PowerTopic; color: (n: string) => string }) {
  const max = Math.max(0.1, ...d.days.map((x) => x.kwh));
  const names = d.now.machines.map((m) => m.name);
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex items-center justify-between text-[11px] text-faint">
        <span>最近 {d.days.length} 天每天用电</span>
        <span className="num">最高 {kwh(max)}</span>
      </div>
      <div className="flex h-[104px] items-end gap-[3px]">
        {d.days.map((x, i) => (
          <div key={x.date} className="flex h-full min-w-0 flex-1 flex-col justify-end"
            title={`${x.date} · ${kwh(x.kwh)}${money(d, x.kwh) ? ` · ${money(d, x.kwh)}` : ""}${i === d.days.length - 1 ? "（今天，未完）" : ""}\n`
              + names.filter((n) => x.by[n]).map((n) => `${n} ${kwh(x.by[n])}`).join("\n")}>
            <div className="flex flex-col-reverse overflow-hidden rounded-t-[3px] transition-transform duration-500 ease-[var(--ease-out)]"
              style={{ height: `${(x.kwh / max) * 100}%`, opacity: i === d.days.length - 1 ? 0.55 : 1 }}>
              {names.map((n) => x.by[n] ? <div key={n} style={{ height: `${(x.by[n] / x.kwh) * 100}%`, background: color(n) }} /> : null)}
            </div>
          </div>
        ))}
      </div>
      <div className="num flex justify-between text-[10px] text-faint">
        <span>{d.days[0]?.date}</span><span>{d.days[Math.floor(d.days.length / 2)]?.date}</span><span>今天</span>
      </div>
    </div>
  );
}

export function PowerCard({ d }: { d: PowerTopic | undefined }) {
  if (!d) return <div className="card h-[260px] animate-pulse lg:col-span-12" />;
  if (!d.ok || !d.now) {
    return <Card id="res-power" label="电量 // 估算" className="lg:col-span-12"><Problem topic={d} /></Card>;
  }
  const order = d.now.machines.map((m) => m.name);
  const color = (n: string) => PALETTE[Math.max(0, order.indexOf(n)) % PALETTE.length];
  const kpis: [string, number][] = [["今天", d.kwh.today], ["近 7 天", d.kwh.d7], ["近 30 天", d.kwh.d30]];
  // The tip text already gives kWh; with a price set, the badge adds what that is worth.
  const year = (k: number | null) => (k != null && d.price ? `一年约 ${money(d, k)}` : null);
  return (
    <Card id="res-power" label="电量 // 估算 + 显卡实测" className="lg:col-span-12"
      aside={
        <span className="num text-[11px] text-faint" title={d.price?.note || undefined}>
          {d.price ? `${d.price.currency}${d.price.per_kwh.toFixed(3)}/kWh` : "未设电价"}
          {d.price?.expired && <span className="text-amber"> · 电价已过期</span>}
          {d.stale ? " · 数据过期" : ""}
        </span>
      }>
      <div className="grid grid-cols-1 gap-5 md:grid-cols-[minmax(0,0.9fr)_minmax(0,1.3fr)_minmax(0,1.3fr)]">
        <div className="flex min-w-0 flex-col gap-2">
          <div className="text-[11px] text-faint">现在约</div>
          <div className="glow text-[30px] leading-none font-semibold text-violet"><Num value={d.now.w} format={(v) => `${Math.round(v)} W`} /></div>
          <div className="inner mt-1 flex flex-col gap-1 px-3 py-2">
            {kpis.map(([label, v]) => (
              <div key={label} className="flex items-baseline justify-between gap-2 text-[12px]">
                <span className="text-faint">{label}</span>
                <span className="num truncate text-ink">{kwh(v)}{money(d, v) && <span className="ml-2 text-faint">{money(d, v)}</span>}</span>
              </div>
            ))}
          </div>
          <Estimate d={d} />
        </div>
        <Machines d={d} color={color} />
        <Days d={d} color={color} />
      </div>
      {d.tips.length > 0 && (
        <div className="mt-4 flex flex-col gap-2 border-t border-white/[0.06] pt-3">
          <div className="text-[11px] text-faint">可以省电的地方（按最近 7 天）</div>
          {d.tips.map((t) => (
            <div key={`${t.machine}-${t.kind}`} className="inner flex flex-col gap-1 px-3 py-2 text-[12px] sm:flex-row sm:items-start sm:gap-3">
              <span className="num shrink-0 text-[11px]" style={{ color: t.kind === "governor" ? C.amber : C.green }}>
                {t.kind === "gpu" ? "闲置显卡" : t.kind === "idle" ? "空转开机" : "调频策略"}
              </span>
              <span className="min-w-0 flex-1 text-muted">{t.text}</span>
              {year(t.save_kwh_year) && <span className="num shrink-0 text-[11px] text-green">{year(t.save_kwh_year)}</span>}
            </div>
          ))}
        </div>
      )}
      <div className="mt-3 text-[10px] leading-relaxed text-faint">
        没有电表：整机功率 = 空载功率 + 满载增量 × CPU 占用（按硬件估算，不是实测），加上 nvidia-smi 实测的显卡功率；
        关机的时间不计。不含路由器、交换机和 TrueNAS 的 USB 硬盘，也不含随身用的 MacBook。<PriceNote d={d} />
      </div>
    </Card>
  );
}
