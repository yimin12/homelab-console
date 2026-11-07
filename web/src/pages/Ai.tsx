// AI · 开发: which agents are working right now (ai tasks // live), AI usage and cost across the machines, today's activity, quotas, projects and the Orca
// fleet; star-monitor's CI/CD pipeline; and the rising repositories it tracks.
import { Boundary } from "../components/Boundary";
import { useTopic } from "../lib/stream";
import type { AiLiveTopic, AiTopic, CicdTopic, StarsTopic } from "../lib/types";
import { ActivityCard, OrcaCard, ProjectsCard, QuotaCard, UsageCard } from "../widgets/ai/usage";
import { CicdCard } from "../widgets/ai/cicd";
import { LiveCard } from "../widgets/ai/live";
import { StarsCard } from "../widgets/ai/stars";

function Skeleton({ className, h = 260 }: { className: string; h?: number }) {
  return <div className={`card mt-2 animate-pulse ${className}`} style={{ minHeight: h }} />;
}

function Unavailable({ className, label, error }: { className: string; label: string; error?: string }) {
  return (
    <div className={`card relative mt-2 flex min-h-[140px] items-center justify-center p-5 ${className}`}>
      <span className="chip">{label}</span>
      <span className="num text-[12px] text-faint">$ {error || "数据暂时不可用"}</span>
    </div>
  );
}

export default function Ai() {
  const ai = useTopic<AiTopic>("ai");
  const cicd = useTopic<CicdTopic>("cicd");
  const stars = useTopic<StarsTopic>("stars");
  const live = useTopic<AiLiveTopic>("ailive");
  const aiOk = ai?.ok && ai.nodes;

  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {!live ? <Skeleton className="lg:col-span-12" h={140} /> : live.ok && live.nodes ? <Boundary label="LiveCard" className="card mt-2 lg:col-span-12"><LiveCard d={live} /></Boundary> :
        <Unavailable className="lg:col-span-12" label="ai tasks // live" error={(live as unknown as { error?: string }).error} />}
      {!ai ? (
        <><Skeleton className="lg:col-span-8" h={560} /><Skeleton className="lg:col-span-4" h={560} /></>
      ) : aiOk ? (
        <>
          <Boundary label="UsageCard" className="card mt-2 lg:col-span-12"><UsageCard d={ai} /></Boundary>
          <div className="flex min-w-0 flex-col gap-4 lg:col-span-4">
            <Boundary label="ActivityCard" className="card mt-2 lg:col-span-12"><ActivityCard d={ai} /></Boundary>
            <Boundary label="QuotaCard" className="card mt-2 lg:col-span-12"><QuotaCard d={ai} /></Boundary>
          </div>
          <Boundary label="ProjectsCard" className="card mt-2 lg:col-span-12"><ProjectsCard d={ai} /></Boundary>
          <Boundary label="OrcaCard" className="card mt-2 lg:col-span-12"><OrcaCard d={ai} /></Boundary>
        </>
      ) : (
        <Unavailable className="lg:col-span-12" label="ai // tokens · cost" error={(ai as unknown as { error?: string }).error} />
      )}
      {!cicd ? <Skeleton className="lg:col-span-7" /> : cicd.ok && cicd.jobs ? <Boundary label="CicdCard" className="card mt-2 lg:col-span-12"><CicdCard d={cicd} /></Boundary> :
        <Unavailable className="lg:col-span-7" label="ci/cd // star-monitor" error={(cicd as unknown as { error?: string }).error} />}
      {!stars ? <Skeleton className="lg:col-span-5" /> : stars.ok && stars.github ? <Boundary label="StarsCard" className="card mt-2 lg:col-span-12"><StarsCard d={stars} /></Boundary> :
        <Unavailable className="lg:col-span-5" label="stars // rising" error={(stars as unknown as { error?: string }).error} />}
    </div>
  );
}
