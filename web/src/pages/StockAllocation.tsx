// 持仓分布: what the money is in, by underlying. A stock and its options count together (GRAL shares
// plus every GRAL contract), crypto by coin. Sizes are market values in exact cents, as the brokers report
// them; shares of a total are only shown, never fed back into a figure. An option's market value is not
// its exposure (delta): a short call that is worth -$3,000 can move like -100 shares. That is said plainly.
import { useMemo, useState } from "react";
import type { StockHolding } from "../lib/types";

// The dashboard's chart palette (widgets/infra/kit PALETTE), kept here so this module stays pure.
const PALETTE = ["violet", "blue", "pink", "orange", "green", "cyan", "purple", "amber"].map((c) => `var(--color-${c})`);
const fmt2 = (abs: number) => (abs / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const usd = (c: number) => `${c < 0 ? "-" : ""}$${fmt2(Math.abs(c))}`;
const share = (part: number, base: number) => (base ? `${((part / base) * 100).toFixed(2)}%` : "—");

export type Group = { name: string; kind: "stock" | "crypto"; shares: number; options: number; total: number; contracts: number };

const coin = (symbol: string) => (/^[A-Z0-9]+-USD$/.test(symbol) ? symbol.slice(0, -4) : null);

// One row per underlying, largest first by net value. Pure, so it is tested on its own.
export function groupHoldings(rows: StockHolding[]): Group[] {
  const by = new Map<string, Group>();
  for (const h of rows) {
    const c = h.class === "option" ? null : coin(h.symbol);
    const name = h.option?.underlying ?? c ?? h.symbol;
    const g = by.get(name) ?? { name, kind: c ? "crypto" : "stock", shares: 0, options: 0, total: 0, contracts: 0 };
    if (h.class === "option") { g.options += h.value; g.contracts += 1; } else g.shares += h.value;
    g.total += h.value;
    by.set(name, g);
  }
  return [...by.values()].sort((a, b) => b.total - a.total || a.name.localeCompare(b.name));
}

type Rect = { g: Group; x: number; y: number; w: number; h: number };

// Squarified treemap (Bruls et al.) over the groups with a positive value, in a w×h box.
export function treemap(groups: Group[], w: number, h: number): Rect[] {
  const items = groups.filter((g) => g.total > 0);
  const sum = items.reduce((s, g) => s + g.total, 0);
  if (!sum) return [];
  const scale = (w * h) / sum;
  const out: Rect[] = [];
  let x = 0, y = 0, bw = w, bh = h, i = 0;
  while (i < items.length) {
    const side = Math.min(bw, bh);
    const row: Group[] = [];
    let rowSum = 0, worst = Infinity;
    while (i < items.length) {
      const a = items[i].total * scale;
      const next = rowSum + a;
      const areas = [...row.map((r) => r.total * scale), a];
      const max = Math.max(...areas), min = Math.min(...areas);
      const ratio = Math.max((side * side * max) / (next * next), (next * next) / (side * side * min));
      if (row.length && ratio > worst) break;
      row.push(items[i]); rowSum = next; worst = ratio; i++;
    }
    const thick = rowSum / side;
    let off = 0;
    for (const g of row) {
      const len = (g.total * scale) / thick;
      out.push(bw >= bh ? { g, x, y: y + off, w: thick, h: len } : { g, x: x + off, y, w: len, h: thick });
      off += len;
    }
    if (bw >= bh) { x += thick; bw -= thick; } else { y += thick; bh -= thick; }
  }
  return out;
}

const W = 1000, H = 360, MW = 400, MH = 250;

function TreeMap({ rects, w, h, className, hover, setHover, color, invested }: {
  rects: Rect[]; w: number; h: number; className: string; hover: string | null;
  setHover: (name: string | null) => void; color: Map<string, string>; invested: number;
}) {
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className={`w-full ${className}`} role="img" aria-label="按标的的持仓市值分布">
      {rects.map((r) => {
        const big = r.w > 70 && r.h > 34, huge = r.w > 180 && r.h > 60;
        return (
          <g key={r.g.name} onMouseEnter={() => setHover(r.g.name)} onMouseLeave={() => setHover(null)}>
            <rect x={r.x + 1} y={r.y + 1} width={Math.max(0, r.w - 2)} height={Math.max(0, r.h - 2)} rx={4}
              fill={color.get(r.g.name) ?? "var(--color-faint)"} opacity={hover && hover !== r.g.name ? 0.35 : 0.85}>
              <title>{`${r.g.name} ${usd(r.g.total)} · 占持仓 ${share(r.g.total, invested)}`}</title>
            </rect>
            {big && (
              <text x={r.x + 8} y={r.y + 20} className="num" fontSize={huge ? 18 : 12} fill="#0b0b12" fontWeight={600}>
                {r.g.name}
                <tspan x={r.x + 8} dy={huge ? 22 : 15} fontSize={huge ? 13 : 10.5} fontWeight={500}>{share(r.g.total, invested)}</tspan>
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

export function Allocation({ holdings, net }: { holdings: StockHolding[]; net: number }) {
  const groups = useMemo(() => groupHoldings(holdings), [holdings]);
  const invested = useMemo(() => holdings.reduce((s, h) => s + h.value, 0), [holdings]);
  const wide = useMemo(() => treemap(groups, W, H), [groups]);
  const tall = useMemo(() => treemap(groups, MW, MH), [groups]);
  const [hover, setHover] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const color = new Map(groups.slice(0, PALETTE.length).map((g, i) => [g.name, PALETTE[i]]));
  const top = (n: number) => groups.slice(0, n).reduce((s, g) => s + g.total, 0);
  const max = Math.max(1, ...groups.map((g) => Math.abs(g.total)));
  const shown = all ? groups : groups.slice(0, 12);
  const negative = groups.filter((g) => g.total <= 0);
  const mapProps = { hover, setHover, color, invested };
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap gap-x-5 gap-y-1 text-[11.5px]">
        <span className="text-faint">持仓市值 <span className="num text-ink">{usd(invested)}</span></span>
        <span className="text-faint">净值 <span className="num text-ink">{usd(net)}</span></span>
        <span className="text-faint">第一大 <span className="num text-ink">{share(top(1), invested)}</span></span>
        <span className="text-faint">前 3 <span className="num text-ink">{share(top(3), invested)}</span></span>
        <span className="text-faint">前 5 <span className="num text-ink">{share(top(5), invested)}</span></span>
        <span className="text-faint">{groups.length} 个标的</span>
      </div>
      {/* Wide screens get a wide map; phones a near-square one, so the labels stay readable. */}
      <TreeMap rects={wide} w={W} h={H} className="hidden sm:block" {...mapProps} />
      <TreeMap rects={tall} w={MW} h={MH} className="sm:hidden" {...mapProps} />
      <div tabIndex={0} role="region" aria-label="持仓分布表" className="route-table scroll-thin -mx-1 max-h-40 overflow-auto px-1">
        <table className="num w-full min-w-[525px] text-[12px] whitespace-nowrap">
          <thead>
            <tr className="text-left text-[10.5px] text-faint">
              <th className="py-1 pr-3 font-normal">标的</th>
              <th className="py-1 pr-3 font-normal">占持仓</th>
              <th className="py-1 pr-3 text-right font-normal">合计</th>
              <th className="py-1 pr-3 text-right font-normal">正股 / 币</th>
              <th className="py-1 pr-3 text-right font-normal">期权（市值）</th>
              <th className="py-1 text-right font-normal">占净值</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((g) => (
              <tr key={g.name} className={`border-t border-line ${hover === g.name ? "bg-white/5" : ""}`}
                onMouseEnter={() => setHover(g.name)} onMouseLeave={() => setHover(null)}>
                <td className="py-1.5 pr-3">
                  <span className="mr-2 inline-block h-2 w-2 rounded-sm align-middle" style={{ background: color.get(g.name) ?? "var(--color-faint)" }} />
                  <span className="text-ink">{g.name}</span>
                  {g.kind === "crypto" && <span className="ml-1 text-[10.5px] text-faint">加密</span>}
                  {g.contracts > 0 && <span className="ml-1 text-[10.5px] text-faint">{g.contracts} 个期权</span>}
                </td>
                <td className="w-[28%] py-1.5 pr-3">
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 flex-1 rounded bg-white/5">
                      <div className={`h-1.5 rounded ${g.total < 0 ? "bg-red" : ""}`}
                        style={{ width: `${(Math.abs(g.total) / max) * 100}%`, background: g.total < 0 ? undefined : color.get(g.name) ?? "var(--color-faint)" }} />
                    </div>
                    <span className={`w-[52px] text-right ${g.total < 0 ? "text-red" : "text-ink"}`}>{share(g.total, invested)}</span>
                  </div>
                </td>
                <td className={`py-1.5 pr-3 text-right ${g.total < 0 ? "text-red" : "text-ink"}`}>{usd(g.total)}</td>
                <td className="py-1.5 pr-3 text-right text-muted">{g.shares ? usd(g.shares) : "—"}</td>
                <td className={`py-1.5 pr-3 text-right ${g.options < 0 ? "text-red" : "text-muted"}`}>{g.contracts ? usd(g.options) : "—"}</td>
                <td className="py-1.5 text-right text-muted">{share(g.total, net)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {groups.length > 12 && (
        <button type="button" className="btn self-start" onClick={() => setAll(!all)}>{all ? "只看前 12 个" : `看全部 ${groups.length} 个`}</button>
      )}
      <p className="text-[10.5px] leading-relaxed text-faint">
        占持仓 = 该标的市值 ÷ 全部持仓市值 {usd(invested)}（不含现金和融资借款）；占净值 = ÷ 净值 {usd(net)}。
        融资买入时持仓市值会大于净值，所以占净值可以超过 100%。期权按市值计，不等于它对股价的实际敞口（delta）：
        卖出的看涨期权市值是负数，会把合计压低。{negative.length > 0 && ` 合计为负或为零的 ${negative.length} 个标的不进方块图，只在表里。`}
      </p>
    </div>
  );
}
