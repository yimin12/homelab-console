// 首页 = the portal. One compact row about me (clock, weather, the globe with my cities), then every
// app grouped, with key information from inside the apps that have an integration.
import { useTopic } from "../lib/stream";
import { useAdmin } from "../lib/admin";
import { useWhoami } from "../lib/whoami";
import type { AppsTopic, MeTopic } from "../lib/types";
import { GreetingCard, WeatherCard } from "../widgets/weather";
import { GlobeCard } from "../widgets/globe";
import { Portal } from "../widgets/portal";
import { MediaRow } from "../widgets/media";
import { CardsSummary } from "../widgets/cards-summary";
import { StocksSummary } from "../widgets/stocks-summary";
import { CodeSummary } from "../widgets/code-summary";
import { Boundary } from "../components/Boundary";
import { usePendingText } from "../components/Pending";

// Placeholder that says why it is empty: loading, source error, or no connection to the server.
function Skeleton({ className, h = 220, topic, label }: { className: string; h?: number; topic?: unknown; label: string }) {
  const { tone, msg } = usePendingText(topic);
  return (
    <div role={tone === "error" ? "status" : undefined} className={`card mt-2 flex flex-col gap-3 p-5 pt-6 ${className}`} style={{ minHeight: h }}>
      <span className="chip">{label}</span>
      <span className={`num m-auto text-center text-[12px] ${tone === "error" ? "text-amber" : "text-faint"}`}>$ {msg}</span>
    </div>
  );
}

const HERO = ["whoami", "weather", "geo"];

export default function Home() {
  const me = useTopic<MeTopic>("me");
  const apps = useTopic<AppsTopic>("apps");
  const user = useWhoami();
  const admin = useAdmin();

  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {/* The hero row: three cards side by side on desktop; on phones one row that you swipe through,
          snapping card by card (native scroll, so it follows the finger at full frame rate). */}
      {/* From sm up the three cards share the row (no gaps between or after them); each keeps at least
          300 px, so when three do not fit the row scrolls sideways instead of squeezing them. */}
      <div className="snap-row -mx-4 flex scroll-px-4 gap-3 overflow-x-auto px-4 pb-1 sm:-mx-6 sm:scroll-px-6 sm:px-6 md:-mx-8 md:scroll-px-8 md:px-8 lg:col-span-12 lg:gap-4">
        {(me?.ok && me.home
          ? [<GreetingCard key="g" me={me} user={user} />, <WeatherCard key="w" me={me} />, <GlobeCard key="o" me={me} />]
          : HERO.map((l) => <Skeleton key={l} label={l} className="h-full" topic={me} />)
        ).map((card, i) => (
          <div key={i} className="page-in flex w-[86%] shrink-0 flex-col sm:w-auto sm:min-w-[300px] sm:flex-1 sm:basis-0 [&>*]:flex-1"
            style={{ animationDelay: `${i * 25}ms` }}>
            <Boundary label={HERO[i]} className="card mt-2">{card}</Boundary>
          </div>
        ))}
      </div>
      {admin.unlocked && <CardsSummary />}
      {admin.unlocked && <StocksSummary />}
      <CodeSummary />
      {apps?.ok && Array.isArray(apps.groups) && Array.isArray(apps.apps)
        ? <Boundary label="apps" className="card mt-2 lg:col-span-12"><Portal data={apps} /></Boundary>
        : <Skeleton label="apps" className="lg:col-span-12" h={480} topic={apps} />}
      <Boundary label="media" className="card mt-2 lg:col-span-12"><MediaRow /></Boundary>
    </div>
  );
}
