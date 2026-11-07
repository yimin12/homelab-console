// TrueNAS, ported from the old TrueNAS panel: pool health and room left, dataset treemap, memory
// split (ZFS cache / services / free), the 7-day disk activity heatmap, 24 h I/O per disk, CPU and
// network over the last hour, disks and alerts.
import { motion } from "motion/react";
import { useState } from "react";
import { Segmented } from "../../components/Segmented";
import { spring } from "../../lib/motion";
import { Card } from "../../components/Card";
import { Num } from "../../components/Num";
import type { NasTopic } from "../../lib/types";
import { Axis, bytes, C, dur, Dot, Heatmap, Kpi, Legend, Lines, PALETTE, Problem, rate, Treemap, UsageBar } from "./kit";

// Netdata reports disks in KiB/s and network interfaces in kilobits/s (as the old panel noted).
const kib = (v: number) => rate(v * 1024);
const kbit = (k: number) => (k >= 1e6 ? `${(k / 1e6).toFixed(1)} Gb/s` : k >= 1000 ? `${(k / 1000).toFixed(1)} Mb/s` : `${k.toFixed(k < 10 ? 1 : 0)} kb/s`);
const hm = (ts: number) => new Date(ts * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

// The old panel's heatmap tabs: disk / CPU / network over the last 7 days, hour by hour.
const HEAT = {
  disk: { label: "磁盘活动", color: "135,113,246", format: (v: number) => kib(v) },
  cpu: { label: "CPU", color: "242,127,182", format: (v: number) => `${v.toFixed(1)}%` },
  net: { label: "网络", color: "117,158,255", format: (v: number) => kbit(v) },
} as const;

export function NasCard({ data }: { data?: NasTopic }) {
  const [heat, setHeat] = useState<keyof typeof HEAT>("disk");
  const d = data;
  if (!d?.pool) {
    return <Card id="nas" label="truenas // tank" className="lg:col-span-12"><Problem text={d?.error} topic={d} /></Card>;
  }
  const total = d.pool.used + d.pool.free;
  const m = d.mem ?? { total: 0, available: 0, arc: 0 };
  const arc = Math.min(m.arc, m.total), avail = Math.min(m.available, m.total - arc);
  const mem = { total: m.total, arc, available: avail };
  const services = Math.max(0, m.total - arc - avail);
  const lanes = d.lanes;
  const laneNames = lanes ? Object.keys(lanes.disks) : [];
  const laneLabels = lanes ? [0, 0.25, 0.5, 0.75, 1].map((f) => hm(lanes.t[Math.min(lanes.t.length - 1, Math.round(f * (lanes.t.length - 1)))])) : [];
  const live = d.live;
  const liveLabels = live ? [0, 0.5, 1].map((f) => hm(live.t[Math.min(live.t.length - 1, Math.round(f * (live.t.length - 1)))])) : [];

  const detail = (
    <div className="flex flex-col gap-6">
      {d.week && (
        <div>
          <div className="label mb-2">网络 · 过去 7 天（每小时）</div>
          <Heatmap t={d.week.t} values={d.week.net} format={kbit} color="117,158,255" />
        </div>
      )}
      {d.week && (
        <div>
          <div className="label mb-2">CPU · 过去 7 天（每小时）</div>
          <Heatmap t={d.week.t} values={d.week.cpu} format={(v) => `${v.toFixed(1)}%`} color="242,127,182" />
        </div>
      )}
      <div>
        <div className="label mb-2">数据集</div>
        <div className="grid gap-2 sm:grid-cols-2">
          {(d.datasets ?? []).map((s) => (
            <div key={s.name} className="inner flex justify-between px-3 py-2 text-[12px]"><span>{s.name}</span><span className="num text-muted">{bytes(s.used)}</span></div>
          ))}
        </div>
      </div>
    </div>
  );

  return (
    <Card id="nas" label={`truenas // ${d.pool.name}`} className="lg:col-span-12" detail={detail} detailTitle="truenas // history"
      aside={<span className="num text-[11px] text-faint">TrueNAS {d.version} · 运行 {dur(d.uptime)} · 点开看 7 天</span>}>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        {/* Left: health, capacity, memory, datasets */}
        <div className="flex min-w-0 flex-col gap-3">
          <div className="grid grid-cols-2 gap-2">
            <Kpi label="存储池" color={d.pool.healthy ? C.green : C.red}>
              <span className="inline-flex items-center gap-1.5"><Dot ok={d.pool.healthy} />{d.pool.status}</span>
            </Kpi>
            <Kpi label="已用"><Num value={d.pool.used / total * 100} format={(v) => `${v.toFixed(1)}%`} /></Kpi>
            <Kpi label="剩余" color={C.green}>{bytes(d.pool.free)}</Kpi>
            <Kpi label="告警" color={(d.alerts?.length ?? 0) ? C.amber : C.green}>{d.alerts?.length ?? 0}</Kpi>
          </div>
          <UsageBar name={`${d.pool.name} · ${d.pool.layout}`} sub={`${d.disks?.length ?? 0} 块盘`} used={d.pool.used} total={total} color={C.cyan} />
          <div>
            <div className="mb-1 flex justify-between text-[11px] text-faint"><span>内存 {bytes(mem.total)}</span>
              <span className="num">ZFS 缓存 {bytes(mem.arc)} · 服务 {bytes(services)} · 空闲 {bytes(mem.available)}</span></div>
            <div className="flex h-2 overflow-hidden rounded-full bg-white/[0.06]">
              {[[mem.arc, C.violet], [services, C.pink], [mem.available, "rgb(255 255 255 / .1)"]].map(([v, c], i) => (
                <div key={i} style={{ width: `${(Number(v) / Math.max(1, mem.total)) * 100}%`, background: String(c) }} />
              ))}
            </div>
          </div>
          <div>
            <div className="label mb-2">数据集 · 占用</div>
            <Treemap items={(d.datasets ?? []).map((s) => ({ name: s.name, value: s.used }))} format={(v) => bytes(v)} height={220} />
          </div>
          <div className="grid grid-cols-3 gap-2">
            {(d.disks ?? []).map((k) => (
              <div key={k.label + k.size} className="inner flex items-center gap-2 px-3 py-2 text-[12px]">
                <Dot ok={k.status === "ONLINE" && !k.errors} />
                <span className="num text-ink">{k.label}</span>
                <span className="num ml-auto text-[11px] text-faint">{k.errors ? `${k.errors} 错` : k.status}</span>
              </div>
            ))}
          </div>
          {!!d.alerts?.length && (
            <div className="flex flex-col gap-1">
              {d.alerts.map((a, i) => (
                <div key={i} className="flex gap-2 text-[11px]"><span className="num shrink-0 text-amber">{a.level}</span><span className="truncate text-muted" title={a.text}>{a.text}</span></div>
              ))}
            </div>
          )}
        </div>

        {/* Right: heatmap, disk lanes, live CPU / network */}
        <div className="flex min-w-0 flex-col gap-4">
          {d.week ? (
            <div onClick={(e) => e.stopPropagation()}>
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="label">{HEAT[heat].label} · 过去 7 天（每小时）</span>
                <Segmented id="nas-heat" value={heat} onChange={setHeat}
                  options={[{ value: "disk", label: "磁盘" }, { value: "cpu", label: "CPU" }, { value: "net", label: "网络" }]} />
              </div>
              <motion.div key={heat} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={spring.soft}>
                <Heatmap t={d.week.t} values={d.week[heat]} format={HEAT[heat].format} color={HEAT[heat].color} aspect={1.05} />
              </motion.div>
            </div>
          ) : <div className="num py-6 text-center text-[12px] text-faint">$ 历史数据加载中…</div>}
          {lanes && laneNames.length > 0 && (
            <div>
              <div className="mb-1 flex items-center justify-between"><span className="label">各盘 I/O · 24 小时</span>
                <Legend items={laneNames.map((n, i) => ({ name: n, color: PALETTE[i % PALETTE.length] }))} /></div>
              <Lines series={laneNames.map((n, i) => ({ name: n, values: lanes.disks[n], color: PALETTE[i % PALETTE.length] }))}
                height={120} format={kib} fill={false} xLabels={lanes.t.map(hm)} />
              <Axis labels={laneLabels} />
            </div>
          )}
          {live && (
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <div className="mb-1 flex justify-between"><span className="label">CPU · 最近 1 小时</span>
                  <span className="num text-[11px] text-ink">{(live.cpu.filter((v) => v != null).at(-1) ?? 0).toFixed(1)}%</span></div>
                <Lines series={[{ name: "CPU", values: live.cpu, color: C.pink }]} height={90} format={(v) => `${v.toFixed(1)}%`} xLabels={live.t.map(hm)} />
                <Axis labels={liveLabels} />
              </div>
              <div>
                <div className="mb-1 flex justify-between"><span className="label">网络 · 最近 1 小时</span>
                  <Legend items={[{ name: "下行", color: C.blue }, { name: "上行", color: C.orange }]} /></div>
                <Lines series={[{ name: "下行", values: live.down, color: C.blue }, { name: "上行", values: live.up, color: C.orange }]}
                  height={90} format={kbit} xLabels={live.t.map(hm)} />
                <Axis labels={liveLabels} />
              </div>
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}
