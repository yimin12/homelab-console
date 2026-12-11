// Home page: the 代码 page in one line (topic "codesum", backend/repos.py summary): how many commits
// are on their way, how many repositories are stuck or failing, and when something last went live.
import { Card } from "../components/Card";
import { navigate } from "../lib/router";
import { useFinanceTopic } from "../lib/admin";
import type { CodeSumTopic, ContribTopic } from "../lib/types";
import { ContribGraph, contribStats } from "./contrib";
import { REPO_COLOR, ago } from "../pages/Code";

const TONE: Record<string, string> = { ok: "text-green", busy: "text-blue", warn: "text-amber", error: "text-red", muted: "text-faint" };

export function CodeSummary() {
  const d = useFinanceTopic<CodeSumTopic>("codesum");
  const c = useFinanceTopic<ContribTopic>("contrib");
  if (!d?.ok || !Array.isArray(d.repos)) return null;
  return (
    <div className="lg:col-span-12">
      <Card id="home-code" label="代码 // 流水线"
        aside={<button type="button" className="hit text-[11px] text-violet hover:underline" onClick={() => navigate("/code")}>全部 →</button>}>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <div className="num flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[13px] text-muted">
            <span><span className="glow text-[18px] font-semibold text-violet">{d.moving}</span> 个在跑</span>
            <span><span className={`text-[18px] font-semibold ${d.stuck ? "text-amber" : "text-ink"}`}>{d.stuck}</span> 个卡住</span>
            {!!d.failing && <span><span className="text-[18px] font-semibold text-red">{d.failing}</span> 个失败</span>}
            <span className="text-faint">最近一次上线 <span className="text-muted">{d.last ? `${ago(d.last.at)}（${d.last.repo}）` : "—"}</span></span>
          </div>
          <div className="flex min-w-0 flex-1 basis-[min(100%,16rem)] flex-wrap gap-2">
            {d.repos.map((r) => (
              <span key={r.id} className="inner flex items-center gap-2 px-2.5 py-1 text-[12px]">
                <i className="inline-block h-2 w-2 rounded-full" style={{ background: REPO_COLOR[r.id] ?? "var(--color-violet)" }} />
                <span className="text-ink">{r.label}</span>
                <span className={TONE[r.tone ?? "muted"]}>{r.chip}</span>
              </span>
            ))}
          </div>
        </div>
        {c?.ok && Array.isArray(c.days) && <Contrib c={c} />}
      </Card>
    </div>
  );
}

// The year of commits in small (widgets/contrib.tsx), with three numbers beside it on wide screens.
function Contrib({ c }: { c: ContribTopic }) {
  const s = contribStats(c);
  return (
    <div className="-mx-5 flex flex-col gap-4 border-t border-line px-5 pt-3 lg:flex-row lg:items-center">
      <div className="min-w-0 flex-1"><ContribGraph d={c} compact /></div>
      <div className="num flex shrink-0 gap-5 text-[12px] text-muted lg:flex-col lg:gap-2 lg:border-l lg:border-line lg:pl-5">
        <span><span className="glow text-[18px] font-semibold text-violet">{s.total}</span> 次提交 · 一年</span>
        <span><span className="text-[18px] font-semibold text-ink">{s.active}</span> 天活跃</span>
        <span>连续 <span className="text-[18px] font-semibold text-ink">{s.current}</span> 天</span>
      </div>
    </div>
  );
}
