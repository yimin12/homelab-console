// 股票: the stock portfolio from Financial Brain (mch-brain), read only. Totals, each broker account
// with its last sync, every broker connection's status, and the holdings (stocks and options in
// separate tables), sortable. Topic "stocks" (backend/stocks.py). Nothing here writes: no sync,
// import or trade; for that, Financial Brain itself.
import { useMemo, useState } from "react";
import { Card } from "../components/Card";
import { useTopic } from "../lib/stream";
import type { StockHolding, StocksTopic, StockSync } from "../lib/types";

const FB_URL = "https://quant.dev.example.com/stock";
const fmt2 = (abs: number) => (abs / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
// Cents to dollars; null (not reported) is "—", never $0.
export const usd = (c: number | null | undefined) => (c == null ? "—" : `${c < 0 ? "-" : ""}$${fmt2(Math.abs(c))}`);
// A change: always signed (+$1.00 / -$1.00).
export const delta = (c: number | null | undefined) => (c == null ? "—" : `${c < 0 ? "-" : c > 0 ? "+" : ""}$${fmt2(Math.abs(c))}`);
export const tone = (c: number | null | undefined) => (c == null || c === 0 ? "text-muted" : c > 0 ? "text-green" : "text-red");
const pct = (part: number | null, base: number | null) => (part == null || !base ? "" : ` (${part >= 0 ? "+" : ""}${((part / Math.abs(base)) * 100).toFixed(2)}%)`);
const qty = (q: number | null) => (q == null ? "—" : q.toLocaleString("en-US", { maximumFractionDigits: 4 }));
const price = (p: number | null) => (p == null ? "—" : `$${p.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`);

const BROKER: Record<string, string> = { ibkr: "IBKR", robinhood: "Robinhood", etrade: "E*Trade", fidelity: "Fidelity", wealthfront: "Wealthfront" };
const PROVIDER: Record<string, string> = { snaptrade: "SnapTrade", ibkr_flex: "IBKR Flex", robinhood_mcp: "Robinhood" };
const PROVIDER_OF: Record<string, string> = { ibkr: "ibkr_flex", robinhood: "robinhood_mcp", etrade: "snaptrade", fidelity: "snaptrade" };
const STATUS: Record<string, [string, string]> = { ok: ["正常", "text-green"], attention: ["需要注意", "text-amber"], reauth_required: ["需要重新授权", "text-red"] };
const when = (iso: string | null) => {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

type SortKey = "value" | "unrealized" | "day_change";
const SORTS: [SortKey, string][] = [["value", "市值"], ["unrealized", "浮盈亏"], ["day_change", "当日"]];

function sortRows(rows: StockHolding[], key: SortKey, desc: boolean) {
  // Nulls always last, whichever way the sort runs.
  return [...rows].sort((a, b) => {
    const x = a[key], y = b[key];
    if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1;
    return desc ? y - x : x - y;
  });
}

function Tile({ label, value, sub, className = "" }: { label: string; value: string; sub?: string; className?: string }) {
  return (
    <div className="card flex min-w-0 flex-col gap-1 px-4 py-3">
      <div className={`glow num truncate text-[18px] font-semibold sm:text-[20px] ${className || "text-violet"}`}>{value}</div>
      <div className="truncate text-[11px] text-faint">{label}{sub && <span className="num"> {sub}</span>}</div>
    </div>
  );
}

function HoldingTable({ rows, options }: { rows: StockHolding[]; options: boolean }) {
  return (
    <div className="scroll-thin -mx-1 overflow-x-auto px-1">
      <table className="num w-full min-w-[640px] text-[12px] whitespace-nowrap">
        <thead>
          <tr className="text-left text-[10.5px] text-faint">
            <th className="py-1.5 pr-3 font-normal">{options ? "期权" : "代码"}</th>
            {options && <th className="py-1.5 pr-3 font-normal">到期</th>}
            <th className="py-1.5 pr-3 text-right font-normal">数量</th>
            <th className="py-1.5 pr-3 text-right font-normal">价格</th>
            <th className="py-1.5 pr-3 text-right font-normal">市值</th>
            <th className="py-1.5 pr-3 text-right font-normal">成本</th>
            <th className="py-1.5 pr-3 text-right font-normal">浮盈亏</th>
            <th className="py-1.5 pr-3 text-right font-normal">当日</th>
            <th className="py-1.5 font-normal">券商</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((h) => (
            <tr key={h.symbol + h.brokers.join()} className="border-t border-white/[0.05]" data-symbol={h.symbol}>
              <td className="max-w-[220px] py-1.5 pr-3">
                {h.option ? (
                  <span className="text-ink">{h.option.underlying} <span className={h.option.type === "call" ? "text-green" : "text-red"}>{h.option.type === "call" ? "C" : "P"}</span> ${h.option.strike}</span>
                ) : (
                  <span className="flex min-w-0 items-baseline gap-2"><span className="text-ink">{h.symbol}</span>
                    {h.description && <span className="truncate font-sans text-[10.5px] text-faint" title={h.description}>{h.description}</span>}</span>
                )}
              </td>
              {options && <td className="py-1.5 pr-3 text-muted">{h.option?.expiry ?? h.symbol}</td>}
              <td className="py-1.5 pr-3 text-right text-muted">{qty(h.quantity)}</td>
              <td className="py-1.5 pr-3 text-right text-muted">{price(h.price)}</td>
              <td className={`py-1.5 pr-3 text-right ${h.value < 0 ? "text-red" : "text-ink"}`}>{usd(h.value)}</td>
              <td className="py-1.5 pr-3 text-right text-muted">{usd(h.cost_basis)}</td>
              <td className={`py-1.5 pr-3 text-right ${tone(h.unrealized)}`}>{delta(h.unrealized)}</td>
              <td className={`py-1.5 pr-3 text-right ${tone(h.day_change)}`}>{delta(h.day_change)}</td>
              <td className="py-1.5 text-[10.5px] whitespace-nowrap text-faint">{h.brokers.map((b) => BROKER[b] ?? b).join(" · ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SyncLine({ sync }: { sync: StockSync[] }) {
  if (!sync.length) return <span className="text-faint">还没有券商连接记录</span>;
  return (
    <span className="flex flex-wrap gap-x-4 gap-y-1">
      {sync.map((s) => {
        const [label, cls] = STATUS[s.status] ?? [s.status, "text-muted"];
        return (
          <span key={s.provider} className="num whitespace-nowrap" title={s.message ?? undefined}>
            <span className="text-muted">{PROVIDER[s.provider] ?? s.provider}</span> <span className={cls}>{label}</span>
            <span className="text-faint"> · {when(s.checked_at)}</span>
            {s.credential_expires_on && <span className="text-faint"> · 凭证到 {s.credential_expires_on}</span>}
          </span>
        );
      })}
    </span>
  );
}

export default function Stocks() {
  const d = useTopic<StocksTopic>("stocks");
  const [sort, setSort] = useState<SortKey>("value");
  const [desc, setDesc] = useState(true);
  const [stocks, options] = useMemo(() => {
    const all = d?.ok ? d.holdings ?? [] : [];
    return [sortRows(all.filter((h) => h.class !== "option"), sort, desc), sortRows(all.filter((h) => h.class === "option"), sort, desc)];
  }, [d, sort, desc]);
  const link = <a className="btn ml-auto" href={FB_URL} target="_blank" rel="noreferrer">在 Financial Brain 里打开 ↗</a>;
  if (!d) return <div className="rise grid gap-4"><div className="card h-[320px] animate-pulse" /></div>;
  if (!d.ok || !d.totals) {
    return <div className="card mt-2 flex min-h-[140px] flex-col items-center justify-center gap-3 p-5 text-center">
      <span className="num text-[12px] text-faint">$ Financial Brain 暂时连不上</span>
      <a className="btn" href={FB_URL} target="_blank" rel="noreferrer">在 Financial Brain 里打开 ↗</a>
    </div>;
  }
  const t = d.totals;
  const sync = new Map(d.sync.map((s) => [s.provider, s]));
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      <div className="flex flex-wrap items-center gap-2 text-[11.5px] lg:col-span-12">
        <span className="text-faint">只读 · 数据来自 Financial Brain{d.stale && <span className="text-amber"> · 暂时读不到新数据，显示的是上一次的</span>}</span>
        {link}
      </div>
      <div className="grid grid-cols-2 gap-3 lg:col-span-12 lg:grid-cols-4">
        <Tile label="总市值（含现金）" value={usd(t.value)} />
        <Tile label="浮动盈亏" value={delta(t.unrealized)} sub={pct(t.unrealized, t.cost_basis)} className={tone(t.unrealized)} />
        <Tile label="今日变动" value={delta(t.day_change)} className={tone(t.day_change)} />
        <Tile label="现金" value={usd(t.cash)} className={t.cash < 0 ? "text-red" : ""} />
      </div>
      {(t.missing_cost > 0 || t.missing_day_change > 0) && (
        <div className="-mt-2 text-[10.5px] text-faint lg:col-span-12">
          {t.missing_cost > 0 && `${t.missing_cost} 个持仓没有成本，不计入浮动盈亏`}{t.missing_cost > 0 && t.missing_day_change > 0 && "；"}
          {t.missing_day_change > 0 && `${t.missing_day_change} 个持仓没有当日变动，不计入今日变动`}
        </div>
      )}
      <Card id="stock-accounts" label={`accounts // ${d.accounts.length} 个账户`} className="lg:col-span-12">
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {d.accounts.map((a) => {
            const s = sync.get(PROVIDER_OF[a.broker] ?? "");
            return (
              <div key={a.broker + a.label} className="inner flex min-w-0 flex-col gap-0.5 px-3 py-2">
                <div className="flex items-baseline gap-2 text-[12.5px]">
                  <span className="shrink-0 text-ink">{BROKER[a.broker] ?? a.broker}</span>
                  <span className="truncate text-[11px] text-faint" title={a.label}>{a.label}</span>
                  <span className="num ml-auto shrink-0 text-ink">{usd(a.value)}</span>
                </div>
                <div className="num flex flex-wrap gap-x-2 text-[10.5px] text-faint">
                  <span>现金 <span className={a.cash < 0 ? "text-red" : ""}>{usd(a.cash)}</span></span>
                  <span>· {a.positions} 个持仓</span>
                  <span>· 数据日 {a.as_of ?? "—"}</span>
                  <span>· 同步 {a.source === "api" ? when(s?.checked_at ?? null) : "文件导入"}</span>
                  {a.warnings > 0 && <span className="text-amber">· {a.warnings} 条提示</span>}
                </div>
              </div>
            );
          })}
        </div>
        <div className="mt-3 flex flex-wrap items-baseline gap-2 text-[11px]">
          <span className="text-faint">同步状态</span>
          <SyncLine sync={d.sync} />
        </div>
      </Card>
      <Card id="stock-holdings" label={`holdings // ${stocks.length} 只`} className="lg:col-span-12"
        aside={
          <span className="flex items-center gap-1" role="group" aria-label="排序">
            {SORTS.map(([k, label]) => (
              <button key={k} type="button" className={`btn ${sort === k ? "text-ink" : ""}`} aria-pressed={sort === k}
                onClick={() => (sort === k ? setDesc(!desc) : (setSort(k), setDesc(true)))}>
                {label}{sort === k ? (desc ? " ↓" : " ↑") : ""}
              </button>
            ))}
          </span>
        }>
        {stocks.length ? <HoldingTable rows={stocks} options={false} /> : <p className="text-[12px] text-faint">没有股票持仓</p>}
      </Card>
      {options.length > 0 && (
        <Card id="stock-options" label={`options // ${options.length} 个期权`} className="lg:col-span-12">
          <HoldingTable rows={options} options />
        </Card>
      )}
    </div>
  );
}
