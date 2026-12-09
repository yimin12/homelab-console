// Charts for the 股票 page, plain SVG scaled between the lowest and highest value (a portfolio moves by
// fractions of a percent, so a chart from zero would be a flat line). Labels are HTML so they never stretch.
// NetValue: today's net value from Financial Brain (one point per 5 minutes) against the previous close.
// MiniSpark: one stock's price through its last session, in the holdings table.
import { useMemo, useState } from "react";

const W = 400, H = 100;
const fmt2 = (abs: number) => (abs / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const usd = (c: number) => `${c < 0 ? "-" : ""}$${fmt2(Math.abs(c))}`;
const signed = (c: number) => `${c < 0 ? "-" : c > 0 ? "+" : ""}$${fmt2(Math.abs(c))}`;
const hhmm = (sec: number) => new Date(sec * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });

// 9:30 New York on a session date (YYYY-MM-DD), as epoch seconds, whatever the browser's own time zone.
export function sessionOpen(session: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(session);
  if (!m) return null;
  const est = Date.UTC(+m[1], +m[2] - 1, +m[3], 14, 30) / 1000; // 9:30 EST = 14:30 UTC
  const hour = Number(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "2-digit", hourCycle: "h23" }).format(est * 1000));
  return hour === 10 ? est - 3600 : est; // in summer (EDT) 14:30 UTC is 10:30 there
}

// The x range: the regular session, stretched if recordings run past the close.
export function span(points: [number, number][], session: string | null): [number, number] {
  const first = points[0][0], last = points[points.length - 1][0];
  const open = session ? sessionOpen(session) : null;
  if (open == null) return [first, Math.max(last, first + 1)];
  return [Math.min(open, first), Math.max(open + 6.5 * 3600, last)];
}

function scale(values: number[]) {
  const lo = Math.min(...values), hi = Math.max(...values);
  const pad = (hi - lo) * 0.08 || Math.max(1, Math.abs(hi) * 0.001);
  return (v: number) => H - ((v - (lo - pad)) / (hi - lo + 2 * pad)) * H;
}

export function NetValue({ points, previous, session }: { points: [number, number][]; previous: number | null; session: string | null }) {
  const [hover, setHover] = useState<number | null>(null);
  const geo = useMemo(() => {
    if (points.length < 2) return null;
    const [x0, x1] = span(points, session);
    const y = scale([...points.map((p) => p[1]), ...(previous == null ? [] : [previous])]);
    const x = (t: number) => ((t - x0) / (x1 - x0)) * W;
    const d = points.map(([t, v], i) => `${i ? "L" : "M"}${x(t).toFixed(1)},${y(v).toFixed(1)}`).join("");
    return { x, y, d, x0, x1 };
  }, [points, previous, session]);
  if (!geo) return <p className="text-[11.5px] text-faint">今天还没有足够的净值记录（开盘后每分钟记录一次）</p>;
  const last = points[points.length - 1];
  const base = previous ?? points[0][1];
  const up = last[1] >= base;
  const color = up ? "var(--color-green)" : "var(--color-red)";
  // A refresh can shorten the series under a resting pointer (a new session): fall back to the newest point.
  const at = hover != null && hover < points.length ? hover : null;
  const shown = at == null ? last : points[at];
  const change = shown[1] - base;
  return (
    <div className="grid gap-1.5">
      <div className="num flex flex-wrap items-baseline gap-x-3 text-[11.5px]">
        <span className="text-faint">{hhmm(shown[0])}</span>
        <span className="text-[14px] text-ink">{usd(shown[1])}</span>
        <span className={change > 0 ? "text-green" : change < 0 ? "text-red" : "text-muted"}>
          {signed(change)}{base ? ` (${change >= 0 ? "+" : ""}${((change / Math.abs(base)) * 100).toFixed(2)}%)` : ""}
        </span>
        <span className="text-faint">{previous != null ? `对比前收盘 ${usd(previous)}` : "对比今天第一笔记录"}</span>
      </div>
      <div className="relative h-[120px]"
        onPointerMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const t = geo.x0 + ((e.clientX - r.left) / r.width) * (geo.x1 - geo.x0);
          let best = 0;
          points.forEach((p, i) => { if (Math.abs(p[0] - t) < Math.abs(points[best][0] - t)) best = i; });
          setHover(best);
        }}
        onPointerLeave={() => setHover(null)}>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-label="当日净值走势" role="img">
          {previous != null && (
            <line x1="0" x2={W} y1={geo.y(previous)} y2={geo.y(previous)} stroke="rgb(255 255 255 / .25)" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />
          )}
          <path d={`${geo.d}L${geo.x(last[0]).toFixed(1)},${H}L${geo.x(points[0][0]).toFixed(1)},${H}Z`} fill={color} opacity={0.1} />
          <path d={geo.d} fill="none" stroke={color} strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
        </svg>
        {at != null && (
          <div className="pointer-events-none absolute top-0 bottom-0 w-px bg-white/25" style={{ left: `${(geo.x(points[at][0]) / W) * 100}%` }} />
        )}
      </div>
      <div className="num flex justify-between text-[10px] text-faint">
        <span>{hhmm(geo.x0)}</span><span>{hhmm((geo.x0 + geo.x1) / 2)}</span><span>{hhmm(geo.x1)}</span>
      </div>
    </div>
  );
}

export function MiniSpark({ values }: { values: number[] | undefined }) {
  if (!values || values.length < 2) return <span className="inline-block h-[16px] w-[64px]" />;
  const lo = Math.min(...values), hi = Math.max(...values), w = 64, h = 16;
  const y = (v: number) => (hi === lo ? h / 2 : h - 1 - ((v - lo) / (hi - lo)) * (h - 2));
  const d = values.map((v, i) => `${i ? "L" : "M"}${((i / (values.length - 1)) * w).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const color = values[values.length - 1] >= values[0] ? "var(--color-green)" : "var(--color-red)";
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width={w} height={h} className="inline-block align-middle" aria-hidden>
      <path d={d} fill="none" stroke={color} strokeWidth="1.2" />
    </svg>
  );
}
