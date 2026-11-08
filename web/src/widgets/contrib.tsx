// Ambient contribution graph (topic "contrib", backend/contrib.py): one cell per day over the last
// year, commits on every deploying repository, Sunday on top like GitHub's. "Ambient": filled cells
// glow in the dashboard's violet→blue, breathe in a slow wave that runs from left to right, and a soft
// aurora sits behind the busiest stretch. All of it is CSS (styles.css, .contrib-*); nothing runs per
// frame in JS, and reduced motion stops it. Hover (or tap) a day to read it in the line below.
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { REPO_COLOR } from "../pages/Code";
import type { ContribDay, ContribTopic } from "../lib/types";

const CELL = 11;
const GAP = 3;
const WEEKDAY = ["日", "一", "二", "三", "四", "五", "六"];
const repoColor = (id: string) => REPO_COLOR[id] ?? "var(--color-violet)";

const parse = (iso: string) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
};
const iso = (t: Date) => t.toISOString().slice(0, 10);
const addDays = (t: Date, n: number) => new Date(t.getTime() + n * 86400000);
const label = (t: Date) => `${t.getUTCMonth() + 1}月${t.getUTCDate()}日 周${WEEKDAY[t.getUTCDay()]}`;

// GitHub-style levels: quarters of the busiest day in view.
function level(n: number, max: number) {
  if (!n) return 0;
  if (max <= 1) return 2;
  const r = n / max;
  return r >= 0.75 ? 4 : r >= 0.5 ? 3 : r >= 0.25 ? 2 : 1;
}

export function streaks(days: Map<string, ContribDay>, start: Date, today: Date) {
  let longest = 0, run = 0, current = 0;
  for (let t = start; t <= today; t = addDays(t, 1)) {
    run = days.get(iso(t))?.n ? run + 1 : 0;
    longest = Math.max(longest, run);
  }
  // The current streak may still continue today: count back from today, or from yesterday if today is empty.
  let t = days.get(iso(today))?.n ? today : addDays(today, -1);
  while (t >= start && days.get(iso(t))?.n) { current++; t = addDays(t, -1); }
  return { longest, current };
}

// How many weeks fit the box, and how big a cell: the graph fills the card's width and never scrolls
// sideways. A wide card grows the cells (up to 18 px); a narrow screen shows fewer weeks at 11 px.
function useFit(max: number, cap: number, min = 10) {
  const ref = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState({ weeks: max, cell: CELL });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const room = el.clientWidth - 22;
      const cell = Math.floor((room + GAP) / max - GAP);
      setFit(cell >= CELL ? { weeks: max, cell: Math.min(cap, cell) }
        : { weeks: Math.max(min, Math.min(max, Math.floor((room + GAP) / (CELL + GAP)))), cell: CELL });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [max, cap, min]);
  return [ref, fit] as const;
}

export function ContribGraph({ d, compact = false }: { d: ContribTopic; compact?: boolean }) {
  const [box, { weeks, cell }] = useFit(53, compact ? 12 : 18);
  const [pick, setPick] = useState<string | null>(null);
  const model = useMemo(() => {
    const byDay = new Map(d.days.map((x) => [x.d, x]));
    const today = parse(d.today);
    const first = addDays(parse(d.start), (53 - weeks) * 7);
    const cols: { t: Date; n: number }[][] = [];
    for (let w = 0; w < weeks; w++) {
      const col = [];
      for (let k = 0; k < 7; k++) {
        const t = addDays(first, w * 7 + k);
        col.push({ t, n: t > today ? -1 : byDay.get(iso(t))?.n ?? 0 });
      }
      cols.push(col);
    }
    const shown = cols.flat().filter((c) => c.n > 0);
    const max = Math.max(1, ...shown.map((c) => c.n));
    // Where the aurora sits: the column with most commits in a 5-week window.
    let best = weeks - 1, bestSum = -1;
    for (let w = 0; w < weeks; w++) {
      const s = cols.slice(Math.max(0, w - 2), w + 3).flat().reduce((a, c) => a + Math.max(0, c.n), 0);
      if (s > bestSum) { bestSum = s; best = w; }
    }
    // Month names over the column that holds the 1st, skipped when too close to the previous one.
    let lastAt = -9;
    const months = cols.map((col, w) => {
      const first1 = col.find((c) => c.t.getUTCDate() === 1);
      if (!first1 || w - lastAt < 3 || w > weeks - 2) return "";
      lastAt = w;
      return `${first1.t.getUTCMonth() + 1}月`;
    });
    return { byDay, today, first, cols, max, total: shown.reduce((a, c) => a + c.n, 0), active: shown.length, best, bestSum, months };
  }, [d, weeks]);

  const focus = pick ?? d.today;
  const fd = model.byDay.get(focus);
  const ft = parse(focus);
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div ref={box} className="contrib relative min-w-0 overflow-hidden" onMouseLeave={() => setPick(null)}
        style={{ "--cell": `${cell}px` } as CSSProperties}>
        {model.bestSum > 0 && (
          <div aria-hidden className="contrib-aurora"
            style={{ left: 22 + model.best * (cell + GAP) + cell / 2 } as CSSProperties} />
        )}
        <div className="relative flex gap-[3px]" style={{ paddingLeft: 22 }}>
          <div aria-hidden className="absolute left-0 top-[16px] grid text-[9.5px] text-faint" style={{ rowGap: GAP, gridAutoRows: cell, alignItems: "center" }}>
            {WEEKDAY.map((w, i) => <span key={w} className={i % 2 ? "" : "invisible"}>{w}</span>)}
          </div>
          {model.cols.map((col, w) => (
            <div key={w} className="flex flex-col gap-[3px]">
              <span aria-hidden className="relative h-[13px]"><span className="absolute left-0 top-0 whitespace-nowrap text-[9.5px] leading-[11px] text-faint">{model.months[w]}</span></span>
              {col.map((c) => {
                const key = iso(c.t);
                if (c.n < 0) return <i key={key} className="contrib-cell contrib-future" />;
                const lv = level(c.n, model.max);
                const isToday = key === d.today;
                return (
                  <i key={key} data-l={lv} title={`${label(c.t)} · ${c.n} 次提交`}
                    className={`contrib-cell ${isToday ? "contrib-today" : ""} ${key === focus && pick ? "contrib-pick" : ""}`}
                    style={{ "--w": w } as CSSProperties}
                    onMouseEnter={() => setPick(key)} onClick={() => setPick(key)} />
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-[12px]">
        <span className="num text-ink">{label(ft)}{focus === d.today ? "（今天）" : ""}</span>
        <span className="num text-violet">{fd?.n ?? 0} 次提交</span>
        {fd && Object.entries(fd.r).sort((a, b) => b[1] - a[1]).map(([rid, n]) => (
          <span key={rid} className="flex items-center gap-1 text-muted">
            <i className="inline-block h-1.5 w-1.5 rounded-full" style={{ background: repoColor(rid) }} />
            {d.repos.find((r) => r.id === rid)?.label ?? rid}<span className="num text-ink">{n}</span>
          </span>
        ))}
        <span className="ml-auto flex items-center gap-1 text-[10.5px] text-faint">
          少{[0, 1, 2, 3, 4].map((l) => <i key={l} data-l={l} className="contrib-cell contrib-legend" />)}多
        </span>
      </div>
    </div>
  );
}

// The 24-hour rhythm of the last 30 days: when commits happen.
export function ContribHours({ hours }: { hours: number[] }) {
  const max = Math.max(1, ...hours);
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex h-12 items-end gap-[3px]">
        {hours.map((n, h) => (
          <div key={h} title={`${h}:00–${h + 1}:00 · ${n} 次`} className="contrib-bar flex-1 rounded-t-[3px]"
            style={{ height: `${Math.max(6, (n / max) * 100)}%`, opacity: n ? 0.35 + 0.65 * (n / max) : 0.18 } as CSSProperties} />
        ))}
      </div>
      <div className="num flex justify-between text-[9.5px] text-faint"><span>0 点</span><span>6</span><span>12</span><span>18</span><span>24</span></div>
    </div>
  );
}

export function contribStats(d: ContribTopic) {
  const byDay = new Map(d.days.map((x) => [x.d, x]));
  const { longest, current } = streaks(byDay, parse(d.start), parse(d.today));
  const busiest = d.days.reduce<ContribDay | null>((a, x) => (!a || x.n > a.n ? x : a), null);
  return {
    total: d.days.reduce((a, x) => a + x.n, 0), active: d.days.length, longest, current,
    busiest: busiest ? { label: label(parse(busiest.d)), n: busiest.n } : null,
    perRepo: d.repos.map((r) => ({ ...r, n: d.days.reduce((a, x) => a + (x.r[r.id] ?? 0), 0) })).filter((r) => r.n > 0)
      .sort((a, b) => b.n - a.n),
  };
}
