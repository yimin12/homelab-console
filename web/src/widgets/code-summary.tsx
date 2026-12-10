import { MetricLink } from "../components/MetricLink";
import { useFinanceTopic } from "../lib/admin";
import type { CodeSumTopic } from "../lib/types";

export function CodeSummary() {
  const d = useFinanceTopic<CodeSumTopic>("codesum");
  const failing = d?.failing ?? 0;
  return <MetricLink href="/code/pipeline" label="代码" value={d?.ok ? String(d.moving) : "—"}
    unit={d?.ok && (d.stuck || d.failing) ? `在跑 · ${d.stuck + failing} 项异常` : "流水线进行中"}
    tone={d?.ok && d.failing ? "text-red" : d?.ok && d.stuck ? "text-amber" : undefined} />;
}
