// 股票: the stock portfolio from Financial Brain (mch-brain), read only, fetched every 5 minutes. Totals,
// today's net value, the accounts by broker (broker → account → its holdings), every broker connection's
// status, and the holdings (stocks and options in separate tables), sortable. Holdings and totals are
// Financial Brain's own quoted figures when it has quotes; accounts are as each broker stated them.
// Figures are shown as reported, in exact cents: nothing here estimates, and a total that does not add up
// is said to, never patched. Topic "stocks" (backend/stocks.py). Nothing here writes: no sync,
// import or trade; for that, Financial Brain itself.
import { useMemo, useState } from "react";
import { Card } from "../components/Card";
import { Allocation } from "./StockAllocation";
import { MiniSpark, NetValue } from "./StockCharts";
import { BrokerLogins } from "./StockLogins";
import { useTopic } from "../lib/stream";
import type { StockAccount, StockAccountHolding, StockHolding, StocksTopic, StockSync } from "../lib/types";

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
/** How long a broker sync has been silent: minutes, then hours, then days. */
const silence = (minutes: number) =>
  minutes < 120 ? `${minutes} 分钟` : minutes < 2880 ? `${Math.floor(minutes / 60)} 小时` : `${Math.floor(minutes / 1440)} 天`;
const clock = (sec: number) => new Date(sec * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });

// What the prices on the page are: Financial Brain's quotes, or each broker's statement.
export function quoteState(q: StocksTopic["quotes"]): { label: string; cls: string; quoted: boolean } {
  switch (q?.status) {
    case "live": return { label: "盘中报价", cls: "text-green", quoted: true };
    case "closed": return { label: q.session ? `收盘价 ${q.session}` : "收盘价", cls: "text-muted", quoted: true };
    case "unconfigured": return { label: "未配置行情，按券商结单价", cls: "text-amber", quoted: false };
    case "unavailable": return { label: "行情暂不可用，按券商结单价", cls: "text-amber", quoted: false };
    case "unreachable": return { label: "读不到行情，按券商结单价", cls: "text-amber", quoted: false };
    default: return { label: "券商结单价", cls: "text-muted", quoted: false };
  }
}
const PART: Record<string, string> = { live: "实时报价", "net-value": "当日净值", sparklines: "个股走势" };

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

// spark: each stock's prices through the session (null when they could not be read). quotedPage: the page shows
// quotes, so a holding priced from its statement instead is marked.
function HoldingTable({ rows, options, spark, quotedPage }: { rows: StockHolding[]; options: boolean;
  spark?: Record<string, number[]> | null; quotedPage: boolean }) {
  return (
    <div tabIndex={0} role="region" aria-label={options ? "期权持仓" : "股票持仓"} className="route-table scroll-thin -mx-1 max-h-56 overflow-auto px-1">
      <table className="num w-full min-w-[640px] text-[12px] whitespace-nowrap">
        <thead>
          <tr className="text-left text-[10.5px] text-faint">
            <th className="py-1.5 pr-3 font-normal">{options ? "期权" : "代码"}</th>
            {options && <th className="py-1.5 pr-3 font-normal">到期</th>}
            {!options && spark && <th className="py-1.5 pr-3 font-normal">走势</th>}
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
                  <span className="text-ink">{h.option.underlying} <span className={h.option.type === "call" ? "text-green" : "text-red"}>{h.option.type === "call" ? "C" : "P"}</span> ${h.option.strike}
                    {h.underlying_price != null && <span className="ml-2 text-[10.5px] text-faint">标的 {price(h.underlying_price)}</span>}</span>
                ) : (
                  <span className="flex min-w-0 items-baseline gap-2"><span className="text-ink">{h.symbol}</span>
                    {h.description && <span className="truncate font-sans text-[10.5px] text-faint" title={h.description}>{h.description}</span>}</span>
                )}
              </td>
              {options && <td className="py-1.5 pr-3 text-muted">{h.option?.expiry ?? h.symbol}</td>}
              {!options && spark && <td className="py-1 pr-3"><MiniSpark values={spark[h.symbol]} /></td>}
              <td className="py-1.5 pr-3 text-right text-muted">{qty(h.quantity)}</td>
              <td className="py-1.5 pr-3 text-right text-muted" title={h.quoted ? `报价时间 ${when(h.price_time)}` : "券商结单价"}>
                {price(h.price)}{quotedPage && !h.quoted && <span className="ml-1 font-sans text-[9.5px] text-faint">结单</span>}
              </td>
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
            {s.late_minutes != null && <span className="text-amber"> · 已 {silence(s.late_minutes)}没有同步</span>}
            {s.credential_expires_on && <span className="text-faint"> · 凭证到 {s.credential_expires_on}</span>}
          </span>
        );
      })}
    </span>
  );
}

const brokerCount = (accounts: StockAccount[]) => new Set(accounts.map((a) => a.broker)).size;
const sumOf = (xs: { value: number }[]) => xs.reduce((n, x) => n + x.value, 0);
const CLASS: Record<string, string> = { security: "股票/基金", option: "期权", cash: "现金" };

// Level 1: brokers, each with its total. Level 2: that broker's accounts. Level 3: one account's holdings.
function AccountBrowser({ accounts, sync }: { accounts: StockAccount[]; sync: Map<string, StockSync> }) {
  const brokers = useMemo(() => {
    const by = new Map<string, StockAccount[]>();
    for (const a of accounts) by.set(a.broker, [...(by.get(a.broker) ?? []), a]);
    return [...by.entries()].map(([broker, list]) => ({ broker, list, value: sumOf(list), cash: list.reduce((n, a) => n + a.cash, 0) }))
      .sort((a, b) => b.value - a.value);
  }, [accounts]);
  const [open, setOpen] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const broker = brokers.find((b) => b.broker === open) ?? null;
  const account = broker?.list.find((a) => a.key === picked) ?? null;
  return (
    <div className="grid gap-3">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3" role="list" aria-label="券商">
        {brokers.map((b) => (
          <button key={b.broker} type="button" role="listitem" aria-expanded={open === b.broker}
            className={`inner flex min-w-0 flex-col gap-0.5 px-3 py-2 text-left ${open === b.broker ? "ring-1 ring-violet" : ""}`}
            onClick={() => { setOpen(open === b.broker ? null : b.broker); setPicked(null); }}>
            <div className="flex items-baseline gap-2 text-[12.5px]">
              <span className="shrink-0 text-ink">{BROKER[b.broker] ?? b.broker}</span>
              <span className="text-[11px] text-faint">{b.list.length} 个账户</span>
              <span className="num ml-auto shrink-0 text-ink">{usd(b.value)}</span>
            </div>
            <div className="num text-[10.5px] text-faint">
              {b.list.length > 1 ? "现金净额" : b.cash < 0 ? "融资借款" : "现金"} <span className={b.cash < 0 ? "text-red" : ""}>{usd(b.cash)}</span>
              <span> · {open === b.broker ? "收起 ▴" : "展开 ▾"}</span>
            </div>
          </button>
        ))}
      </div>
      {broker && (
        <div className="grid gap-2 border-l border-line pl-3">
          <div className="text-[11px] text-faint">{BROKER[broker.broker] ?? broker.broker} 的账户（点开看持仓）</div>
          {broker.list.map((a) => {
            const s = sync.get(PROVIDER_OF[a.broker] ?? "");
            return (
              <button key={a.key} type="button" aria-expanded={picked === a.key}
                className={`inner flex min-w-0 flex-col gap-0.5 px-3 py-2 text-left ${picked === a.key ? "ring-1 ring-violet" : ""}`}
                onClick={() => setPicked(picked === a.key ? null : a.key)}>
                <div className="flex items-baseline gap-2 text-[12.5px]">
                  <span className="truncate text-ink" title={a.label}>{a.label}</span>
                  <span className="num ml-auto shrink-0 text-ink">{usd(a.value)}</span>
                </div>
                <div className="num flex flex-wrap gap-x-2 text-[10.5px] text-faint">
                  <span>{a.cash < 0 ? "融资借款" : "现金"} <span className={a.cash < 0 ? "text-red" : ""}>{usd(a.cash)}</span></span>
                  <span>· {a.positions} 个持仓</span>
                  <span>· 数据日 {a.as_of ?? "—"}</span>
                  <span>· 同步 {a.source === "api" ? when(s?.checked_at ?? null) : "文件导入"}</span>
                  {a.warnings.length > 0 && <span className="text-amber">· {a.warnings.length} 条提示</span>}
                </div>
              </button>
            );
          })}
          {account && <AccountDetail account={account} />}
        </div>
      )}
    </div>
  );
}

function AccountDetail({ account: a }: { account: StockAccount }) {
  const listed = sumOf(a.holdings);
  const gap = a.reported == null ? null : a.reported - a.value;
  return (
    <div className="inner grid gap-2 px-3 py-3" aria-label={`${a.label} 的持仓`}>
      <dl className="num grid grid-cols-2 gap-x-4 gap-y-1 text-[11.5px] sm:grid-cols-4">
        <div><dt className="text-faint">按持仓逐项相加</dt><dd className="text-ink">{usd(a.value)}</dd></div>
        <div><dt className="text-faint">券商报告的总额</dt><dd className="text-ink">{a.reported == null ? "券商未单独报告" : usd(a.reported)}</dd></div>
        <div><dt className="text-faint">差额</dt><dd className={gap ? "text-amber" : "text-muted"}>{gap == null ? "—" : delta(gap)}</dd></div>
        <div><dt className="text-faint">{a.cash < 0 ? "融资借款" : "现金"}</dt><dd className={a.cash < 0 ? "text-red" : "text-ink"}>{usd(a.cash)}</dd></div>
      </dl>
      {a.warnings.length > 0 && (
        <ul className="list-disc pl-4 text-[11px] text-amber">
          {a.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}
      {a.holdings.length === 0 ? (
        <p className="text-[11.5px] text-faint">{a.positions > 0 ? "Financial Brain 还没有提供这个账户的持仓明细" : "这个账户没有持仓"}</p>
      ) : (
        <AccountHoldings rows={a.holdings} />
      )}
      {a.holdings.length > 0 && listed !== a.value && (
        <p role="alert" className="text-[11px] text-red">明细合计 {usd(listed)} 与账户总额 {usd(a.value)} 不一致，请以券商为准</p>
      )}
    </div>
  );
}

function AccountHoldings({ rows }: { rows: StockAccountHolding[] }) {
  return (
    <div tabIndex={0} role="region" aria-label="账户持仓" className="route-table scroll-thin -mx-1 max-h-56 overflow-auto px-1">
      <table className="num w-full min-w-[640px] text-[12px] whitespace-nowrap">
        <thead>
          <tr className="text-left text-[10.5px] text-faint">
            <th className="py-1.5 pr-3 font-normal">代码</th>
            <th className="py-1.5 pr-3 font-normal">类别</th>
            <th className="py-1.5 pr-3 text-right font-normal">数量</th>
            <th className="py-1.5 pr-3 text-right font-normal">价格</th>
            <th className="py-1.5 pr-3 text-right font-normal">市值</th>
            <th className="py-1.5 pr-3 text-right font-normal">成本</th>
            <th className="py-1.5 pr-3 text-right font-normal">浮盈亏</th>
            <th className="py-1.5 text-right font-normal">当日</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((h, i) => (
            <tr key={`${h.symbol}:${i}`} className="border-t border-line">
              <td className="py-1.5 pr-3" title={h.description || undefined}>
                <span className="text-ink">{h.option ? `${h.option.underlying} ${h.option.expiry} ${h.option.type === "call" ? "C" : "P"} ${h.option.strike}` : h.symbol}</span>
                {h.description && !h.option && <span className="ml-2 text-faint">{h.description}</span>}
              </td>
              <td className="py-1.5 pr-3 text-faint">{h.class === "cash" && h.value < 0 ? "融资借款" : CLASS[h.class] ?? h.class}</td>
              <td className="py-1.5 pr-3 text-right">{qty(h.quantity)}</td>
              <td className="py-1.5 pr-3 text-right">{price(h.price)}</td>
              <td className={`py-1.5 pr-3 text-right ${h.value < 0 ? "text-red" : "text-ink"}`}>{usd(h.value)}</td>
              <td className="py-1.5 pr-3 text-right">{usd(h.cost_basis)}</td>
              <td className={`py-1.5 pr-3 text-right ${tone(h.unrealized)}`}>{delta(h.unrealized)}</td>
              <td className={`py-1.5 text-right ${tone(h.day_change)}`}>{delta(h.day_change)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Stocks({ tab }: { tab: string }) {
  const d = useTopic<StocksTopic>("stocks");
  const [sort, setSort] = useState<SortKey>("value");
  const [desc, setDesc] = useState(true);
  const [stocks, options] = useMemo(() => {
    const all = d?.ok ? d.holdings ?? [] : [];
    return [sortRows(all.filter((h) => h.class !== "option"), sort, desc), sortRows(all.filter((h) => h.class === "option"), sort, desc)];
  }, [d, sort, desc]);
  const link = <a className="btn ml-auto" href={FB_URL} target="_blank" rel="noreferrer">在 Financial Brain 里打开 ↗</a>;
  if (tab === "accounts") return <Accounts data={d} />;
  if (!d) return <div className="rise grid gap-4"><div className="card h-[320px] animate-pulse" /></div>;
  if (!d.ok || !d.totals) {
    return <div className="card mt-2 flex min-h-[140px] flex-col items-center justify-center gap-3 p-5 text-center">
      <span className="num text-[12px] text-faint">$ Financial Brain 暂时连不上</span>
      <a className="btn" href={FB_URL} target="_blank" rel="noreferrer">在 Financial Brain 里打开 ↗</a>
    </div>;
  }
  const t = d.totals;
  const qs = quoteState(d.quotes);
  // Older caches (before quotes) have no statement_value: their value is the statement's.
  const stated = t.statement_value ?? t.value;
  const repriced = qs.quoted ? t.value - stated : 0;
  const failed = (d.failed ?? []).filter((f) => f !== "live" || d.quotes?.status !== "unreachable").map((f) => PART[f] ?? f);
  const minutes = Math.round((d.every ?? 300) / 60);
  const intraday = d.intraday?.points.length ? d.intraday : null;
  const hasAllocation = (d.holdings ?? []).length > 0;
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      <div className="flex flex-wrap items-center gap-2 text-[11.5px] lg:col-span-12">
        <span className="text-faint">只读 · 数据来自 Financial Brain · 每 {minutes} 分钟更新 · 上次 <span className="num">{clock(d.at)}</span>
          {" · "}<span className={qs.cls} title={d.quotes?.message ?? undefined}>{qs.label}</span>
          {d.stale && <span className="text-amber"> · 暂时读不到新数据，显示的是上一次的</span>}
          {failed.length > 0 && <span className="text-amber"> · 暂时读不到：{failed.join("、")}</span>}</span>
        {link}
      </div>
      {tab === "overview" ? <>
        <div className={`grid grid-cols-2 gap-3 lg:col-span-12 ${t.cash_split ? "lg:grid-cols-5" : "lg:grid-cols-4"}`}>
          <Tile label="总市值（含现金，扣除融资）" value={usd(t.value)} />
          <Tile label="浮动盈亏" value={delta(t.unrealized)} sub={pct(t.unrealized, t.cost_basis)} className={tone(t.unrealized)} />
          <Tile label="今日变动" value={delta(t.day_change)} className={tone(t.day_change)} />
          {t.cash_split ? (
            <>
              <Tile label="现金余额" value={usd(t.cash_split.held)} />
              <Tile label="融资借款（保证金账户欠款）" value={usd(t.cash_split.borrowed)} className={t.cash_split.borrowed < 0 ? "text-red" : ""} />
            </>
          ) : (
            <Tile label="现金（含融资借款）" value={usd(t.cash)} className={t.cash < 0 ? "text-red" : ""} />
          )}
        </div>
        {t.accounts_sum !== stated && (
          <div role="alert" className="-mt-2 text-[11px] text-red lg:col-span-12">
            各账户合计 {usd(t.accounts_sum)} 与结单总额 {usd(stated)} 不一致（差 {delta(stated - t.accounts_sum)}），请以券商为准
          </div>
        )}
        {repriced !== 0 && (
          <div className="-mt-2 text-[10.5px] text-faint lg:col-span-12">
            总市值按报价重新计价：各账户结单合计 <span className="num">{usd(stated)}</span>，报价变动 <span className={`num ${tone(repriced)}`}>{delta(repriced)}</span>
            {(d.quotes?.not_quoted ?? 0) > 0 && `；${d.quotes!.not_quoted} 个持仓没有报价，按结单价`}
          </div>
        )}
        {(t.missing_cost > 0 || t.missing_day_change > 0) && (
          <div className="-mt-2 text-[10.5px] text-faint lg:col-span-12">
            {t.missing_cost > 0 && `${t.missing_cost} 个持仓没有成本，不计入浮动盈亏`}{t.missing_cost > 0 && t.missing_day_change > 0 && "；"}
            {t.missing_day_change > 0 && `${t.missing_day_change} 个持仓没有当日变动，不计入今日变动`}
          </div>
        )}
        {intraday && (
          <Card id="stock-intraday" label={`today // 当日净值${intraday.session ? ` · ${intraday.session}` : ""}`}
            className={hasAllocation ? "self-start lg:col-span-5" : "lg:col-span-12"}>
            <NetValue points={intraday.points} previous={intraday.previous_close} session={intraday.session} />
          </Card>
        )}
        {hasAllocation && (
          <Card id="stock-allocation" label="allocation // 持仓分布（正股和期权合并）"
            className={intraday ? "lg:col-span-7" : "lg:col-span-12"}>
            <Allocation holdings={d.holdings} net={t.value} />
          </Card>
        )}
      </> : <>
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
          {stocks.length ? <HoldingTable rows={stocks} options={false} spark={d.sparklines?.series} quotedPage={qs.quoted} />
            : <p className="text-[12px] text-faint">没有股票持仓</p>}
        </Card>
        {options.length > 0 && (
          <Card id="stock-options" label={`options // ${options.length} 个期权`} className="lg:col-span-12">
            <HoldingTable rows={options} options quotedPage={qs.quoted} />
          </Card>
        )}
      </>}
    </div>
  );
}

function Accounts({ data }: { data?: StocksTopic }) {
  const d = data?.ok && data.totals ? data : null;
  const sync = d?.sync ?? [];
  const byProvider = new Map(sync.map((row) => [row.provider, row]));
  return (
    <Card id="stock-accounts" label={d ? `accounts // ${brokerCount(d.accounts)} 家券商 · ${d.accounts.length} 个账户` : "accounts // 券商"}>
      {d ? <>
        {quoteState(d.quotes).quoted && <p className="text-[10.5px] text-faint">账户金额是各券商最近一次结单的数（数据日见每个账户），不含之后的报价变动</p>}
        <AccountBrowser accounts={d.accounts} sync={byProvider} />
        <div className="flex flex-wrap items-baseline gap-2 text-[11px]">
          <span className="text-faint">同步状态</span>
          <SyncLine sync={sync} />
        </div>
      </> : <p className="text-[12px] text-faint">{data ? "账户数据暂时不可用" : "正在读取账户数据…"}</p>}
      <BrokerLogins sync={sync} />
    </Card>
  );
}
