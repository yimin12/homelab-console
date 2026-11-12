// AI · Agents: one page for everything AI, read top to bottom as "tell it → watch it → what it cost → what it built".
//   1. 指挥  — talk to the Router; Orca machines and their agent sessions      (topics "agents", "ailive")
//   2. 进行中 — worker tasks, live sessions on every machine, Mac executor and
//              speculative issue runs                                        (topics "agents", "ailive")
//   3. 用量  — AI usage and cost across the machines, today's activity, quotas,
//              projects and the Orca fleet                                   (topic "ai")
//   4. 开发  — star-monitor's CI/CD pipeline and the rising repositories it tracks (topics "cicd", "stars")
// A sticky jump bar links the sections; /agents (old bookmarks, ⌘K "派任务") lands on #command.
import { useEffect, useState, type ReactNode } from "react";
import { Boundary } from "../components/Boundary";
import { useTopic } from "../lib/stream";
import type { AgentsTopic, AiLiveTopic, AiTopic, CicdTopic, StarsTopic } from "../lib/types";
import { AgentsCommand, AgentsRunners, AgentsTasks } from "../widgets/ai/agents";
import { ActivityCard, OrcaCard, ProjectsCard, QuotaCard, UsageCard } from "../widgets/ai/usage";
import { CicdCard } from "../widgets/ai/cicd";
import { LiveCard } from "../widgets/ai/live";
import { ContextCard } from "../widgets/ai/context";
import { StarsCard } from "../widgets/ai/stars";

const SECTIONS = [
  { id: "command", label: "指挥", hint: "router" },
  { id: "running", label: "进行中", hint: "tasks · live" },
  { id: "usage", label: "用量", hint: "tokens · cost" },
  { id: "dev", label: "开发", hint: "ci/cd · stars" },
  { id: "context", label: "上下文", hint: "agents · skills · memory" },  // admins only: last, so hiding it renumbers nothing
] as const;
type SectionId = (typeof SECTIONS)[number]["id"];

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

function Section({ id, n, children }: { id: SectionId; n: number; children: ReactNode }) {
  const s = SECTIONS.find((x) => x.id === id)!;
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="grid scroll-mt-20 grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      <h2 id={`${id}-h`} className="num col-span-full mt-4 flex items-baseline gap-3 text-[13px] text-muted first:mt-0">
        <span className="text-violet">0{n}</span>
        <span className="text-ink">{s.label}</span>
        <span className="text-faint">// {s.hint}</span>
        <span className="h-px flex-1 self-center bg-line" aria-hidden />
      </h2>
      {children}
    </section>
  );
}

// Which section is on screen, for the jump bar.
function useActiveSection(): SectionId {
  const [active, setActive] = useState<SectionId>("command");
  useEffect(() => {
    const els = SECTIONS.map((s) => document.getElementById(s.id)).filter((e): e is HTMLElement => !!e);
    const io = new IntersectionObserver(
      (entries) => {
        const top = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
        if (top) setActive(top.target.id as SectionId);
      },
      { rootMargin: "-15% 0px -70% 0px" },
    );
    els.forEach((e) => io.observe(e));
    return () => io.disconnect();
  }, []);
  return active;
}

function JumpBar({ hide }: { hide: SectionId[] }) {
  const active = useActiveSection();
  const jump = (id: SectionId) => {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
    history.replaceState(null, "", `#${id}`);
  };
  return (
    <nav aria-label="页内分区" className="sticky top-2 z-20 mb-1 flex w-fit max-w-full gap-1 overflow-x-auto rounded-full border border-line bg-[#0c0919] p-1">
      {SECTIONS.filter((s) => !hide.includes(s.id)).map((s, i) => (
        <button key={s.id} onClick={() => jump(s.id)} aria-current={active === s.id ? "location" : undefined}
          className={`num shrink-0 rounded-full px-3 py-1 text-[12px] whitespace-nowrap transition-colors ${active === s.id ? "bg-violet/25 text-ink" : "text-muted hover:text-ink"}`}>
          <span className="text-faint">0{i + 1}</span> {s.label}
        </button>
      ))}
    </nav>
  );
}

export default function Ai() {
  const agents = useTopic<AgentsTopic>("agents");
  const ai = useTopic<AiTopic>("ai");
  const cicd = useTopic<CicdTopic>("cicd");
  const stars = useTopic<StarsTopic>("stars");
  const live = useTopic<AiLiveTopic>("ailive");
  const aiOk = ai?.ok && ai.nodes;
  const [ctxHidden, setCtxHidden] = useState(false);  // not an admin: no 上下文 section at all

  // Arriving with a #section (or from /agents, see router.ts), scroll to it once the page is in.
  useEffect(() => {
    const id = location.hash.slice(1);
    if (id) requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView({ block: "start" }));
  }, []);

  return (
    <div className="rise flex flex-col gap-4">
      <JumpBar hide={ctxHidden ? ["context"] : []} />

      <Section id="command" n={1}>
        <AgentsCommand data={agents} />
      </Section>

      <Section id="running" n={2}>
        <AgentsTasks data={agents} />
        {!live ? <Skeleton className="lg:col-span-12" h={140} /> : live.ok && live.nodes ? <Boundary label="LiveCard" className="card mt-2 lg:col-span-12"><LiveCard d={live} /></Boundary> :
          <Unavailable className="lg:col-span-12" label="ai tasks // live" error={errOf(live)} />}
        <AgentsRunners data={agents} />
      </Section>

      <Section id="usage" n={3}>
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
      </Section>

      <Section id="dev" n={4}>
        {!cicd ? <Skeleton className="lg:col-span-12" /> : cicd.ok && cicd.jobs ? <Boundary label="CicdCard" className="card mt-2 lg:col-span-12"><CicdCard d={cicd} /></Boundary> :
          <Unavailable className="lg:col-span-12" label="ci/cd // star-monitor" error={errOf(cicd)} />}
        {!stars ? <Skeleton className="lg:col-span-12" /> : stars.ok && stars.github ? <Boundary label="StarsCard" className="card mt-2 lg:col-span-12"><StarsCard d={stars} /></Boundary> :
          <Unavailable className="lg:col-span-12" label="stars // rising" error={errOf(stars)} />}
      </Section>

      {!ctxHidden && (
        <Section id="context" n={5}>
          <Boundary label="ContextCard" className="card mt-2 lg:col-span-12"><ContextCard onForbidden={() => setCtxHidden(true)} /></Boundary>
        </Section>
      )}
    </div>
  );
}
