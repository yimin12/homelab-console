import { MetricLink } from "../components/MetricLink";
import { useTopic } from "../lib/stream";
import type { StocksTopic } from "../lib/types";
import { usd } from "../pages/Stocks";

export function StocksSummary() {
  const d = useTopic<StocksTopic>("stocks");
  return <MetricLink href="/stocks/overview" label="股票"
    value={d?.ok && d.totals ? usd(d.totals.value) : "—"} unit="总市值" />;
}
