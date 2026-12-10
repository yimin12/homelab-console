import { useTopic } from "../lib/stream";
import { useAdmin } from "../lib/admin";
import { useWhoami } from "../lib/whoami";
import type { AppsTopic, MeTopic } from "../lib/types";
import { GreetingCard, GreetingWeather, WeatherCard } from "../widgets/weather";
import { GlobeCard } from "../widgets/globe";
import { Portal } from "../widgets/portal";
import { MediaRow } from "../widgets/media";
import { CardsSummary } from "../widgets/cards-summary";
import { StocksSummary } from "../widgets/stocks-summary";
import { CodeSummary } from "../widgets/code-summary";
import { Boundary } from "../components/Boundary";
import { Card } from "../components/Card";
import { Pending } from "../components/Pending";

export default function Home({ tab }: { tab: string }) {
  if (tab === "media") return <div className="rise grid gap-4 lg:grid-cols-12"><MediaRow /></div>;
  if (tab === "local") return <Local />;
  return <HomeApps />;
}

function HomeApps() {
  const me = useTopic<MeTopic>("me");
  const apps = useTopic<AppsTopic>("apps");
  const user = useWhoami();
  const admin = useAdmin();
  return (
    <div className="rise grid gap-3">
      <GreetingWeather me={me} user={user} />
      <div className={`grid gap-2 ${admin.unlocked ? "grid-cols-3" : "grid-cols-1"}`}>
        {admin.unlocked && <CardsSummary />}
        {admin.unlocked && <StocksSummary />}
        <CodeSummary />
      </div>
      {apps?.ok && Array.isArray(apps.groups) && Array.isArray(apps.apps)
        ? <Boundary label="应用" className="card mt-2"><Portal data={apps} /></Boundary>
        : <Card id="home-apps" label="应用"><Pending topic={apps} /></Card>}
    </div>
  );
}

function Local() {
  const me = useTopic<MeTopic>("me");
  const user = useWhoami();
  if (!me?.ok || !me.home) return <Card id="home-local" label="天气与城市"><Pending topic={me} /></Card>;
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      <Boundary label="问候" className="lg:col-span-4"><GreetingCard me={me} user={user} /></Boundary>
      <Boundary label="天气" className="lg:col-span-4"><WeatherCard me={me} /></Boundary>
      <Boundary label="城市" className="lg:col-span-4"><GlobeCard me={me} /></Boundary>
    </div>
  );
}
