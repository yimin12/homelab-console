// Building blocks for the 基础设施 page: formatting, usage bars ("还剩 X"), SVG charts whose labels are
// HTML (so they never stretch), a day × hour heatmap, a treemap and small status bits.
import { useMemo, useState, type ReactNode } from "react";
import { motion } from "motion/react";
import { spring } from "../../lib/motion";
import { Pending } from "../../components/Pending";

export const C = {
  violet: "var(--color-violet)", blue: "var(--color-blue)", purple: "var(--color-purple)", pink: "var(--color-pink)",
  orange: "var(--color-orange)", green: "var(--color-green)", cyan: "var(--color-cyan)", red: "var(--color-red)", amber: "var(--color-amber)",
};
export const PALETTE = [C.violet, C.blue, C.pink, C.orange, C.green, C.cyan, C.purple, C.amber];

export function bytes(n?: number | null, digits = 1) {
  if (n == null || !Number.isFinite(n)) return "—";
  const u = ["B", "KB", "MB", "GB", "TB", "PB"];
  let i = 0, v = n;
  while (Math.abs(v) >= 1000 && i < u.length - 1) { v /= 1000; i++; }
  return `${v.toFixed(i < 2 ? 0 : digits)} ${u[i]}`;
}
export const rate = (n?: number | null) => (n == null ? "—" : `${bytes(n)}/s`);
export const pct = (x: number, d = 1) => `${(x * 100).toFixed(d)}%`;
export function dur(sec?: number | null) {
  if (!sec) return "—";
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  return d ? `${d}天${h}时` : h ? `${h}时${m}分` : `${m}分`;
}
export function ago(ts?: number | null) {
  if (!ts) return "—";
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "刚刚";
  if (s < 5400) return `${Math.round(s / 60)} 分钟前`;
  if (s < 172800) return `${Math.round(s / 3600)} 小时前`;
  return `${Math.round(s / 86400)} 天前`;
}
export const tone = (v: number, warn: number, bad: number) => (v >= bad ? C.red : v >= warn ? C.amber : C.green);

// The card has nothing to draw: say why (source error, empty, waiting, stream down). `topic` is the
// whole topic, so a failure of the topic itself (ok:false, error) is shown even when the card reads a
// nested field whose own error is empty.
export function Problem({ text, topic }: { text?: string; topic?: unknown }) {
  return <Pending text={text} topic={topic} />;
}

// Thin bar with a label row: name · used / total · 还剩 X. Colour turns amber/red as it fills.
export function UsageBar({ name, sub, used, total, color, delay = 0, compact = false }: {
  name: ReactNode; sub?: ReactNode; used: number; total: number; color?: string; delay?: number; compact?: boolean;
}) {
  const f = total ? Math.min(1, used / total) : 0;
  const c = f > 0.9 ? C.red : f > 0.8 ? C.amber : color ?? C.violet;
  if (compact) {
    // One line per location: name, bar, used / total, space left. Details in the title tooltip.
    return (
      <div className="flex h-6 min-w-0 items-center gap-2 text-[12px]" title={`${bytes(used)} / ${bytes(total)}`}>
        <span className="w-[38%] min-w-0 truncate"><span className="text-ink">{name}</span>{sub && <span className="ml-1.5 text-[11px] text-faint">{sub}</span>}</span>
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
          <motion.div className="h-full rounded-full" style={{ background: c, originX: 0, boxShadow: `0 0 8px ${c}` }}
            initial={{ scaleX: 0 }} animate={{ scaleX: f }} transition={{ ...spring.soft, delay }} />
        </div>
        <span className="num w-[78px] shrink-0 text-right text-[11px]" style={{ color: f > 0.8 ? c : "var(--color-green)" }}>
          剩 {bytes(Math.max(0, total - used))}
        </span>
      </div>
    );
  }
  return (
    <div className="min-w-0">
      <div className="flex items-baseline gap-2 text-[12px]">
        <span className="truncate text-ink">{name}</span>
        {sub && <span className="truncate text-faint">{sub}</span>}
        <span className="num ml-auto shrink-0 text-muted">{bytes(used)} / {bytes(total)}</span>
      </div>
      <div className="mt-1 flex items-center gap-2">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
          <motion.div className="h-full rounded-full" style={{ background: c, originX: 0, boxShadow: `0 0 8px ${c}` }}
            initial={{ scaleX: 0 }} animate={{ scaleX: f }} transition={{ ...spring.soft, delay }} />
        </div>
        <span className="num w-[86px] shrink-0 text-right text-[11px]" style={{ color: f > 0.8 ? c : "var(--color-green)" }}>
          还剩 {bytes(Math.max(0, total - used))}
        </span>
      </div>
    </div>
  );
}

// Line chart for one or more series over the same x. preserveAspectRatio="none" stretches the
// lines; the hover readout and axis are HTML.
export function Lines({ series, height = 110, max, xLabels, format = (v) => v.toFixed(1), fill = true }: {
  series: { name: string; values: (number | null)[]; color: string }[];
  height?: number; max?: number; xLabels?: string[]; format?: (v: number) => string; fill?: boolean;
}) {
  const W = 400, H = 100;
  const n = Math.max(1, ...series.map((s) => s.values.length));
  const top = max ?? Math.max(1e-9, ...series.flatMap((s) => s.values.filter((v): v is number => v != null)));
  const [hover, setHover] = useState<number | null>(null);
  const paths = useMemo(() => series.map((s) => {
    let d = "", open = false;
    s.values.forEach((v, i) => {
      if (v == null) { open = false; return; }
      const x = (i / Math.max(1, n - 1)) * W, y = H - (Math.min(v, top) / top) * (H - 6) - 2;
      d += `${open ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
      open = true;
    });
    return d;
  }), [series, n, top]);
  return (
    <div className="relative" style={{ height }}
      onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setHover(Math.round(((e.clientX - r.left) / r.width) * (n - 1))); }}
      onPointerLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
        {[0.25, 0.5, 0.75].map((g) => <line key={g} x1="0" x2={W} y1={H * g} y2={H * g} stroke="rgb(255 255 255 / .05)" vectorEffect="non-scaling-stroke" />)}
        {series.map((s, i) => (
          <g key={s.name}>
            {fill && <motion.path d={`${paths[i]}L${W},${H}L0,${H}Z`} fill={s.color} initial={{ opacity: 0 }} animate={{ opacity: 0.1 }} transition={{ delay: 0.4 }} />}
            <motion.path d={paths[i]} fill="none" stroke={s.color} strokeWidth="1.6" vectorEffect="non-scaling-stroke"
              initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1.1, ease: [0.22, 1, 0.36, 1] }} />
          </g>
        ))}
      </svg>
      {hover != null && (
        <>
          <div className="pointer-events-none absolute top-0 bottom-0 w-px bg-white/25" style={{ left: `${(hover / Math.max(1, n - 1)) * 100}%` }} />
          <div className="pointer-events-none absolute -top-1 z-10 -translate-x-1/2 -translate-y-full rounded-lg bg-[#1d1638] px-2 py-1 text-[11px] whitespace-nowrap shadow-xl"
            style={{ left: `${Math.min(85, Math.max(15, (hover / Math.max(1, n - 1)) * 100))}%` }}>
            {xLabels?.[hover] && <span className="num mr-2 text-faint">{xLabels[hover]}</span>}
            {series.map((s) => s.values[hover] != null && (
              <span key={s.name} className="num mr-2" style={{ color: s.color }}>{s.name} {format(s.values[hover]!)}</span>
            ))}
          </div>
        </>
      )}
      <span className="num pointer-events-none absolute top-0 right-0 text-[10px] text-faint">{format(top)}</span>
    </div>
  );
}

export function Axis({ labels }: { labels: string[] }) {
  return <div className="num mt-1 flex justify-between text-[10px] text-faint">{labels.map((l, i) => <span key={i}>{l}</span>)}</div>;
}

export function Legend({ items }: { items: { name: string; color: string; value?: string }[] }) {
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted">
      {items.map((i) => (
        <span key={i.name} className="flex items-center gap-1.5">
          <span className="h-1.5 w-3 rounded-full" style={{ background: i.color }} />{i.name}
          {i.value && <span className="num text-ink">{i.value}</span>}
        </span>
      ))}
    </div>
  );
}

export function Spark({ values, color = C.violet, height = 28, max }: { values: (number | null)[]; color?: string; height?: number; max?: number }) {
  const v = values.filter((x): x is number => x != null);
  if (v.length < 2) return <div style={{ height }} />;
  const top = max ?? Math.max(...v), W = 100;
  const d = values.map((x, i) => x == null ? "" : `${i && values[i - 1] != null ? "L" : "M"}${(i / (values.length - 1)) * W},${height - (x / (top || 1)) * (height - 3) - 1}`).join("");
  return (
    <svg viewBox={`0 0 ${W} ${height}`} preserveAspectRatio="none" className="w-full" style={{ height }}>
      <path d={`${d}L${W},${height}L0,${height}Z`} fill={color} opacity={0.12} />
      <motion.path d={d} fill="none" stroke={color} strokeWidth="1.5" vectorEffect="non-scaling-stroke"
        initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.9 }} />
    </svg>
  );
}

// Day × hour heatmap (rows = days, newest last; columns = hour of day). Cells pop in with a stagger.
export function Heatmap({ t, values, format, color = "135,113,246", aspect = 1.6 }: {
  t: number[]; values: (number | null)[]; format: (v: number) => string; color?: string; aspect?: number;
}) {
  const rows = useMemo(() => {
    const byDay = new Map<string, (number | null)[]>();
    t.forEach((ts, i) => {
      const d = new Date(ts * 1000);
      const key = d.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit", weekday: "short" });
      if (!byDay.has(key)) byDay.set(key, Array(24).fill(null));
      byDay.get(key)![d.getHours()] = values[i];
    });
    return [...byDay.entries()].slice(-7);
  }, [t, values]);
  const max = Math.max(1e-9, ...values.filter((v): v is number => v != null));
  return (
    <div className="flex flex-col gap-[3px]">
      {rows.map(([day, cells], r) => (
        <div key={day} className="flex items-center gap-2">
          <span className="num w-[66px] shrink-0 text-[10px] text-faint">{day}</span>
          <div className="grid flex-1 gap-[3px]" style={{ gridTemplateColumns: "repeat(24, minmax(0, 1fr))" }}>
            {cells.map((v, h) => (
              <motion.span key={h} title={v == null ? `${day} ${h}:00 无数据` : `${day} ${h}:00 · ${format(v)}`}
                className="rounded-[3px]"
                style={{ aspectRatio: aspect, background: v == null ? "rgb(255 255 255 / .03)" : `rgba(${color},${0.08 + 0.92 * Math.sqrt(v / max)})`,
                  boxShadow: v != null && v / max > 0.6 ? `0 0 8px rgba(${color},.6)` : undefined }}
                initial={{ opacity: 0, scale: 0.4 }} animate={{ opacity: 1, scale: 1 }}
                transition={{ ...spring.bouncy, delay: 0.15 + r * 0.04 + h * 0.008 }} />
            ))}
          </div>
        </div>
      ))}
      <div className="flex items-center gap-2">
        <span className="w-[66px] shrink-0" />
        <div className="num flex flex-1 justify-between text-[10px] text-faint"><span>0</span><span>6</span><span>12</span><span>18</span><span>23</span></div>
      </div>
    </div>
  );
}

// Treemap (slice-and-dice, alternating direction) of named sizes.
export function Treemap({ items, height = 170, format }: { items: { name: string; value: number }[]; height?: number; format: (v: number) => string }) {
  const rects = useMemo(() => {
    const out: { name: string; value: number; x: number; y: number; w: number; h: number; i: number }[] = [];
    const list = items.filter((i) => i.value > 0).sort((a, b) => b.value - a.value);
    let x = 0, y = 0, w = 100, h = 100, rest = list.reduce((s, i) => s + i.value, 0);
    list.forEach((it, i) => {
      const f = rest ? it.value / rest : 0;
      const horizontal = w >= h * 1.4 || i % 2 === 0;
      if (i === list.length - 1) out.push({ ...it, x, y, w, h, i });
      else if (horizontal) { out.push({ ...it, x, y, w: w * f, h, i }); x += w * f; w -= w * f; }
      else { out.push({ ...it, x, y, w, h: h * f, i }); y += h * f; h -= h * f; }
      rest -= it.value;
    });
    return out;
  }, [items]);
  return (
    <div className="relative overflow-hidden rounded-[10px]" style={{ height }}>
      {rects.map((r) => (
        <motion.div key={r.name} title={`${r.name} · ${format(r.value)}`}
          className="absolute overflow-hidden border border-[#0e0b1c] px-1.5 py-1"
          style={{ left: `${r.x}%`, top: `${r.y}%`, width: `${r.w}%`, height: `${r.h}%`,
            background: `color-mix(in oklab, ${PALETTE[r.i % PALETTE.length]} ${Math.max(18, 46 - r.i * 4)}%, #120e25)` }}
          initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} transition={{ ...spring.soft, delay: 0.1 + r.i * 0.05 }}>
          {r.w > 9 && r.h > 14 && (
            <>
              <div className="truncate text-[11px] text-ink">{r.name}</div>
              <div className="num truncate text-[10px] text-muted">{format(r.value)}</div>
            </>
          )}
        </motion.div>
      ))}
    </div>
  );
}

export function Dot({ ok, warn }: { ok: boolean | null | undefined; warn?: boolean }) {
  const c = ok == null ? "bg-faint" : !ok ? "bg-red" : warn ? "bg-amber" : "bg-green";
  return <span className={`inline-block h-2 w-2 shrink-0 rounded-full ${c}`} style={ok ? { boxShadow: "0 0 6px currentColor" } : undefined} />;
}

export function Kpi({ label, children, color }: { label: string; children: ReactNode; color?: string }) {
  return (
    <div className="inner min-w-0 px-3 py-2">
      <div className="truncate text-[11px] text-faint">{label}</div>
      <div className="num truncate text-[18px] leading-tight font-semibold" style={color ? { color } : undefined}>{children}</div>
    </div>
  );
}
