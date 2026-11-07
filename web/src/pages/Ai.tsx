// AI · 开发: AI usage and cost across the machines, today's activity, quotas, projects and the Orca
// fleet; star-monitor's CI/CD pipeline; and the rising repositories it tracks.
import { motion } from "motion/react";
import { stagger } from "../lib/motion";
import { useTopic } from "../lib/stream";
import type { AiTopic, CicdTopic, StarsTopic } from "../lib/types";
import { ActivityCard, OrcaCard, ProjectsCard, QuotaCard, UsageCard } from "../widgets/ai/usage";
import { CicdCard } from "../widgets/ai/cicd";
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
  const aiOk = ai?.ok && ai.nodes;

  return (
    <motion.div variants={stagger} initial="hidden" animate="show" className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {!ai ? (
        <><Skeleton className="lg:col-span-8" h={560} /><Skeleton className="lg:col-span-4" h={560} /></>
      ) : aiOk ? (
        <>
          <UsageCard d={ai} />
          <div className="flex min-w-0 flex-col gap-4 lg:col-span-4">
            <ActivityCard d={ai} />
            <QuotaCard d={ai} />
          </div>
          <ProjectsCard d={ai} />
          <OrcaCard d={ai} />
        </>
      ) : (
        <Unavailable className="lg:col-span-12" label="ai // tokens · cost" error={(ai as unknown as { error?: string }).error} />
      )}
      {!cicd ? <Skeleton className="lg:col-span-7" /> : cicd.ok && cicd.jobs ? <CicdCard d={cicd} /> :
        <Unavailable className="lg:col-span-7" label="ci/cd // star-monitor" error={(cicd as unknown as { error?: string }).error} />}
      {!stars ? <Skeleton className="lg:col-span-5" /> : stars.ok && stars.github ? <StarsCard d={stars} /> :
        <Unavailable className="lg:col-span-5" label="stars // rising" error={(stars as unknown as { error?: string }).error} />}
    </motion.div>
  );
}
