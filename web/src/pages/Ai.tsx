import { navigate } from "../lib/router";
import { Boundary } from "../components/Boundary";
import { useTopic } from "../lib/stream";
import type { AgentsTopic, AiLiveTopic, AiTopic, CicdTopic, StarsTopic } from "../lib/types";
import { AgentsCommand, AgentsRunners, AgentsTasks } from "../widgets/ai/agents";
import { ActivityCard, OrcaCard, ProjectsCard, QuotaCard, UsageCard } from "../widgets/ai/usage";
import { CicdCard } from "../widgets/ai/cicd";
import { LiveCard } from "../widgets/ai/live";
import { ContextCard } from "../widgets/ai/context";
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

const errOf = (t: unknown) => (t as { error?: string } | undefined)?.error;

export default function Ai({ tab }: { tab: string }) {
  const agents = useTopic<AgentsTopic>("agents");
  const ai = useTopic<AiTopic>("ai");
  const cicd = useTopic<CicdTopic>("cicd");
  const stars = useTopic<StarsTopic>("stars");
  const live = useTopic<AiLiveTopic>("ailive");
  const aiOk = ai?.ok && ai.nodes;
  return (
    <div className="rise">
      {tab === "command" && <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
        <AgentsCommand data={agents} />
      </div>}

      {tab === "running" && <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
        <AgentsTasks data={agents} />
        {!live ? <Skeleton className="lg:col-span-12" h={140} /> : live.ok && live.nodes ? <Boundary label="LiveCard" className="card mt-2 lg:col-span-12"><LiveCard d={live} /></Boundary> :
          <Unavailable className="lg:col-span-12" label="ai tasks // live" error={errOf(live)} />}
        <AgentsRunners data={agents} />
      </div>}

      {tab === "usage" && <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
        {!ai ? (
          <><Skeleton className="lg:col-span-12" h={420} /><Skeleton className="lg:col-span-4" h={420} /><Skeleton className="lg:col-span-8" h={420} /></>
        ) : aiOk ? (
          <>
            <Boundary label="UsageCard" className="card mt-2 lg:col-span-12"><UsageCard d={ai} /></Boundary>
            <div className="flex min-w-0 flex-col gap-4 lg:col-span-4">
              <Boundary label="ActivityCard" className="card mt-2"><ActivityCard d={ai} /></Boundary>
              <Boundary label="QuotaCard" className="card mt-2"><QuotaCard d={ai} /></Boundary>
            </div>
            <Boundary label="ProjectsCard" className="card mt-2 lg:col-span-8"><ProjectsCard d={ai} /></Boundary>
            <Boundary label="OrcaCard" className="card mt-2 lg:col-span-12"><OrcaCard d={ai} /></Boundary>
          </>
        ) : (
          <Unavailable className="lg:col-span-12" label="ai // tokens · cost" error={errOf(ai)} />
        )}
      </div>}

      {tab === "dev" && <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
        {!cicd ? <Skeleton className="lg:col-span-12" /> : cicd.ok && cicd.jobs ? <Boundary label="CicdCard" className="card mt-2 lg:col-span-12"><CicdCard d={cicd} /></Boundary> :
          <Unavailable className="lg:col-span-12" label="ci/cd // star-monitor" error={errOf(cicd)} />}
        {!stars ? <Skeleton className="lg:col-span-12" /> : stars.ok && stars.github ? <Boundary label="StarsCard" className="card mt-2 lg:col-span-12"><StarsCard d={stars} /></Boundary> :
          <Unavailable className="lg:col-span-12" label="stars // rising" error={errOf(stars)} />}
      </div>}

      {tab === "context" && <Boundary label="ContextCard" className="card mt-2">
        <ContextCard onForbidden={() => navigate("/ai/command", { replace: true })} />
      </Boundary>}
    </div>
  );
}
