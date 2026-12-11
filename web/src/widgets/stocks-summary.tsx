// Home page (admin mode): the stock portfolio in one line (topic "stocks", backend/stocks.py, every 5 minutes):
// total value, today's change and unrealized P&L, quoted when Financial Brain has quotes, and a note when a
// broker sync has gone quiet. Hidden while Financial Brain cannot be reached.
import { Card } from "../components/Card";
import { navigate } from "../lib/router";
import { useTopic } from "../lib/stream";
import type { StocksTopic } from "../lib/types";
import { delta, quoteState, tone, usd } from "../pages/Stocks";

export function StocksSummary() {
  const d = useTopic<StocksTopic>("stocks");
  if (!d?.ok || !d.totals) return null;
  const t = d.totals;
  const qs = quoteState(d.quotes);
  const late = d.sync.filter((s) => s.late_minutes != null).length;
  return (
    <div className="lg:col-span-12">
      <Card id="home-stocks" label="股票 // portfolio"
        aside={<button type="button" className="hit text-[11px] text-violet hover:underline" onClick={() => navigate("/stocks")}>全部 →</button>}>
        <div className="num flex flex-wrap items-baseline gap-x-6 gap-y-2 text-[13px] text-muted">
          <span>总市值 <span className="glow text-[18px] font-semibold text-violet">{usd(t.value)}</span></span>
          <span>今日 <span className={tone(t.day_change)}>{delta(t.day_change)}</span></span>
          <span>浮盈亏 <span className={tone(t.unrealized)}>{delta(t.unrealized)}</span></span>
          <span className="text-[11.5px] text-faint">{d.accounts.length} 个账户 · {d.holdings.length} 个持仓 · <span className={qs.cls}>{qs.label}</span>
            {late > 0 && <> · <span className="text-amber">{late} 个券商同步停了</span></>}</span>
        </div>
      </Card>
    </div>
  );
}
