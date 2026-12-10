// Health: physical disks (Scrutiny SMART), both AdGuard DNS instances (24 h queries vs blocked, a
// 7-day heatmap, top blocked domains and clients), Uptime Kuma monitors, and the version radar.
import { useState } from "react";
import { Card } from "../../components/Card";
import { Num } from "../../components/Num";
import { Segmented } from "../../components/Segmented";
import type { HealthTopic, RadarTopic } from "../../lib/types";
import { Axis, bytes, C, Dot, Heatmap, Kpi, Legend, Lines, Problem, tone } from "./kit";

const STATUS: Record<number, string> = { 0: "正常", 1: "SMART 失败", 2: "Scrutiny 警告", 3: "SMART + Scrutiny" };

export function DisksCard({ data }: { data?: HealthTopic }) {
  const items = data?.disks?.items ?? [];
  const bad = items.filter((d) => d.status !== 0);
  return (
    <Card id="disks" label="disks // smart" className="lg:col-span-5"
      aside={items.length > 0 && <span className={`num text-[11px] ${bad.length ? "text-red" : "text-green"}`}>{bad.length ? `${bad.length} 块需关注` : "全部正常"}</span>}>
      {!items.length ? <Problem text={data?.disks?.error} topic={data} /> : (
        <div tabIndex={0} role="region" aria-label="磁盘明细" className="scroll-thin flex max-h-80 flex-col gap-1.5 overflow-y-auto">
          {items.map((d) => {
            const t = d.temp ?? 0;
            return (
              <div key={`${d.host}-${d.name}`} className="grid grid-cols-[10px_minmax(0,1fr)_64px_54px_70px] items-center gap-2 border-t border-dashed border-line pt-1.5 text-[12px]">
                <Dot ok={d.status === 0} />
                <div className="min-w-0">
                  <div className="truncate text-ink">{d.model}</div>
                  <div className="num truncate text-[10px] text-faint">{d.host} · {d.name} · {d.type}{d.status ? ` · ${STATUS[d.status] ?? "异常"}` : ""}</div>
                </div>
                <span className="num text-right text-muted">{bytes(d.size, 0)}</span>
                <span className="num text-right" style={{ color: tone(t, 50, 60) }}>{t}°C</span>
                <span className="num text-right text-faint">{d.hours != null ? `${(d.hours / 24 / 365).toFixed(1)} 年` : "—"}</span>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

export function DnsCard({ data }: { data?: HealthTopic }) {
  const list = (data?.dns ?? []).filter((d) => !d.error);
  const [which, setWhich] = useState("adguard-a");
  const d = list.find((x) => x.name === which) ?? list[0];
  if (!d) return <Card id="dns" label="dns // adguard" className="lg:col-span-7"><Problem text={data?.dns?.[0]?.error} topic={data} /></Card>;
  const last24 = (s: number[]) => s.slice(-24);
  const hours = Array.from({ length: d.series.length }, (_, i) => Math.floor(Date.now() / 3600e3) * 3600 - (d.series.length - 1 - i) * 3600);
  const labels = last24(hours).map((t) => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }));
  const detail = (
    <div className="flex flex-col gap-5">
      <div><div className="label mb-2">{d.name} · 每小时查询 · 过去 7 天</div>
        <Heatmap t={hours} values={d.series} format={(v) => `${Math.round(v)} 次`} color="117,158,255" /></div>
      <div><div className="label mb-2">每小时拦截 · 过去 7 天</div>
        <Heatmap t={hours} values={d.blocked_series} format={(v) => `${Math.round(v)} 次`} color="242,127,182" /></div>
    </div>
  );
  return (
    <Card id="dns" label="dns // adguard" className="lg:col-span-7" detail={detail} detailTitle={`dns // ${d.name}`}
      aside={<div onClick={(e) => e.stopPropagation()}><Segmented id="dns" value={d.name} onChange={setWhich}
        options={list.map((x) => ({ value: x.name, label: x.name.replace("adguard-", "").toUpperCase() }))} /></div>}>
      <div className="grid grid-cols-3 gap-2">
        <Kpi label="查询（统计周期）"><Num value={d.queries} format={(v) => Math.round(v).toLocaleString()} /></Kpi>
        <Kpi label="拦截" color={C.pink}><Num value={d.queries ? (d.blocked / d.queries) * 100 : 0} format={(v) => `${v.toFixed(1)}%`} /></Kpi>
        <Kpi label="平均处理">{d.avg_ms} ms</Kpi>
      </div>
      <div className="flex items-center justify-between"><span className="label">过去 24 小时 · 点开看 7 天热力图</span>
        <Legend items={[{ name: "查询", color: C.blue }, { name: "拦截", color: C.pink }]} /></div>
      <Lines series={[{ name: "查询", values: last24(d.series), color: C.blue }, { name: "拦截", values: last24(d.blocked_series), color: C.pink }]}
        height={100} format={(v) => `${Math.round(v)}`} xLabels={labels} />
      <Axis labels={[labels[0], labels[6], labels[12], labels[18], labels.at(-1) ?? ""]} />
      <div className="grid gap-4 sm:grid-cols-2">
        {[["拦截最多", d.top_blocked, C.pink], ["查询最多的设备", d.top_clients, C.blue]].map(([title, rows, color]) => (
          <div key={String(title)}>
            <div className="label mb-1">{String(title)}</div>
            {(rows as { name: string; count: number }[]).map((r) => (
              <div key={r.name} className="flex items-baseline gap-2 border-t border-dashed border-line pt-1 text-[12px]">
                <span className="truncate text-ink">{r.name}</span>
                <span className="num ml-auto shrink-0 text-[11px]" style={{ color: String(color) }}>{r.count.toLocaleString()}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </Card>
  );
}

// Uptime Kuma has about 50 probes, so the card is a wrap of small name tags: offline ones first and in
// red, a certificate only when it runs out within CERT_SOON days. Latency, type and certificate days of
// every probe are in each tag's tooltip and in the detail sheet (tap the card; tooltips need a mouse).
type Monitor = NonNullable<HealthTopic["kuma"]["monitors"]>[number];
const KUMA_TYPE: Record<string, string> = { http: "HTTP", keyword: "HTTP", port: "TCP", dns: "DNS", ping: "Ping" };
const CERT_SOON = 20;
const certSoon = (d: number | null) => d != null && d >= 0 && d <= CERT_SOON;
const certColor = (d: number) => tone(-d, -CERT_SOON, -7);
// Kuma reports -1 ms for a probe that got no answer.
const latency = (m: Monitor) => (m.ms != null && m.ms >= 0 ? `${m.ms} ms` : "—");
const rank = (m: Monitor) => (m.up === false ? 0 : m.up == null ? 1 : 2);
const byStatusThenName = (a: Monitor, b: Monitor) =>
  rank(a) - rank(b) || a.name.localeCompare(b.name, "en", { sensitivity: "base" });
const tip = (m: Monitor) =>
  [m.up === false ? "离线" : m.up == null ? "未知" : null, KUMA_TYPE[m.type] ?? m.type, m.ms != null && m.ms >= 0 ? `${m.ms} ms` : null,
    m.cert_days != null && m.cert_days >= 0 ? `证书剩 ${m.cert_days} 天` : null].filter(Boolean).join(" · ");

export function KumaCard({ data }: { data?: HealthTopic }) {
  const mons = [...(data?.kuma?.monitors ?? [])].sort(byStatusThenName);
  const down = mons.filter((m) => m.up === false);
  const row = "grid grid-cols-[10px_minmax(0,1fr)_40px_60px_52px] items-center gap-2";
  const detail = (
    <div className="flex flex-col gap-1">
      <div className={`${row} label`}><span /><span>监控项</span><span>类型</span><span className="text-right">延迟</span><span className="text-right">证书</span></div>
      {mons.map((m) => (
        <div key={m.name} className={`${row} border-t border-dashed border-line pt-1 text-[12px]`}>
          <Dot ok={m.up} warn={certSoon(m.cert_days)} />
          <span className={`truncate ${m.up === false ? "text-red" : "text-ink"}`}>{m.name}</span>
          <span className="num text-[11px] text-faint">{KUMA_TYPE[m.type] ?? m.type}</span>
          <span className="num text-right text-[11px] text-muted">{latency(m)}</span>
          <span className="num text-right text-[11px]" style={m.cert_days != null && m.cert_days >= 0 ? { color: certColor(m.cert_days) } : undefined}>
            {m.cert_days != null && m.cert_days >= 0 ? `${m.cert_days} 天` : "—"}
          </span>
        </div>
      ))}
    </div>
  );
  return (
    <Card id="kuma" label={mons.length ? `uptime // ${mons.length} probes` : "uptime // probes"}
      detail={mons.length ? detail : undefined} detailTitle={`uptime // ${mons.length} probes`}
      aside={mons.length > 0 && <span className={`num text-[11px] ${down.length ? "text-red" : "text-green"}`}>{mons.length - down.length}/{mons.length} 在线</span>}>
      {!mons.length ? <Problem text={data?.kuma?.error} topic={data} /> : (
        <ul className="flex flex-wrap gap-1.5" aria-label="监控项">
          {mons.map((m) => (
            <li key={m.name} title={tip(m)}
              className={`inline-flex max-w-full items-center gap-1.5 rounded-[var(--radius-inner)] border px-2 py-[3px] text-[11px] leading-4 ${
                m.up === false ? "border-red/50 bg-red/10 text-red" : "border-line bg-[rgb(14_11_28/0.75)] text-muted"}`}>
              <Dot ok={m.up} warn={certSoon(m.cert_days)} />
              <span className="truncate">{m.name}</span>
              {m.up === false && <span className="sr-only">离线</span>}
              {certSoon(m.cert_days) && (
                <span className="num shrink-0 text-[10px]" style={{ color: certColor(m.cert_days!) }}>🔒{m.cert_days}d</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function RadarCard({ data }: { data?: RadarTopic }) {
  const comps = [...(data?.components ?? [])].sort((a, b) => Number(b.behind) - Number(a.behind));
  const behind = comps.filter((c) => c.behind).length;
  return (
    <Card id="radar" label="versions // upgrade radar" className="lg:col-span-5"
      aside={comps.length > 0 && <span className={`num text-[11px] ${behind ? "text-amber" : "text-green"}`}>{behind ? `${behind} 个可升级` : "全部最新"}</span>}>
      {!comps.length ? <Problem text={data?.error} topic={data} /> : (
        <div tabIndex={0} role="region" aria-label="版本明细" className="scroll-thin flex max-h-80 flex-col gap-1 overflow-y-auto">
          {comps.map((c) => (
            <a key={c.name} href={`https://github.com/${c.repo}/releases`} target="_blank" rel="noopener"
              className="flex items-baseline gap-2 border-t border-dashed border-line pt-1 text-[12px] hover:text-violet">
              <span className={c.behind ? "text-amber" : "text-green"}>{c.behind ? "⬆" : "✓"}</span>
              <span className="truncate text-ink">{c.name}</span>
              <span className="num ml-auto shrink-0 text-muted">{c.running}</span>
              {c.behind && <span className="num shrink-0 text-amber">→ {c.latest}</span>}
            </a>
          ))}
        </div>
      )}
    </Card>
  );
}
