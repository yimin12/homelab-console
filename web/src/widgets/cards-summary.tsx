import { MetricLink } from "../components/MetricLink";
import { useTopic } from "../lib/stream";
import type { CardsTopic } from "../lib/types";
import { money } from "../pages/Cards";

export function CardsSummary() {
  const d = useTopic<CardsTopic>("cards");
  return <MetricLink href="/cards/overview" label="信用卡"
    value={d?.ok && d.totals ? money(d.totals.remaining) : "—"} unit="本期剩余" />;
}
