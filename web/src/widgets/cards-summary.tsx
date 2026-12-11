// Home page: this month's credit-card benefits in one line (topic "cards", backend/cards.py): what
// is left, and what runs out within a week. Hidden while Financial Brain cannot be reached.
import { Card } from "../components/Card";
import { navigate } from "../lib/router";
import { useTopic } from "../lib/stream";
import type { CardsTopic } from "../lib/types";
import { money } from "../pages/Cards";

export function CardsSummary() {
  const d = useTopic<CardsTopic>("cards");
  if (!d?.ok || !d.totals) return null;
  const t = d.totals;
  return (
    <div className="lg:col-span-12">
      <Card id="home-cards" label={`信用卡 // ${d.month}`}
        aside={<button type="button" className="hit text-[11px] text-violet hover:underline" onClick={() => navigate("/cards")}>全部 →</button>}>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <div className="num text-[13px] text-muted">
            本期还剩 <span className="glow text-[18px] font-semibold text-violet">{money(t.remaining)}</span>
            <span className="text-faint"> / {money(t.amount)}，已用 {money(t.used)}</span>
          </div>
          {d.expiring.length === 0 ? <span className="text-[12px] text-faint">7 天内没有快到期的权益</span> : (
            <div className="flex min-w-0 flex-1 basis-[min(100%,16rem)] flex-wrap gap-2">
              {d.expiring.slice(0, 4).map((b) => (
                <span key={b.id} className="inner flex items-center gap-2 px-2.5 py-1 text-[12px]">
                  <span className="truncate text-ink">{b.name}</span>
                  <span className="num text-amber">{b.days_left === 0 ? "今天" : `${b.days_left} 天`}</span>
                  <span className="num text-muted">{money(b.remaining)}</span>
                </span>
              ))}
              {d.expiring.length > 4 && <span className="text-[11px] text-faint">还有 {d.expiring.length - 4} 项</span>}
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
