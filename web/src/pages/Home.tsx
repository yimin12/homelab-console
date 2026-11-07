// 首页 = the portal. One compact row about me (clock, weather, the globe with my cities), then every
// app grouped, with key information from inside the apps that have an integration.
import { useEffect, useState } from "react";
import { useTopic } from "../lib/stream";
import type { AppsTopic, MeTopic } from "../lib/types";
import { GreetingCard, WeatherCard } from "../widgets/weather";
import { GlobeCard } from "../widgets/globe";
import { Portal } from "../widgets/portal";
import { MediaRow } from "../widgets/media";

function Skeleton({ className, h = 220 }: { className: string; h?: number }) {
  return <div className={`card mt-2 ${className}`} style={{ minHeight: h }}><span className="chip">loading…</span></div>;
}

export default function Home() {
  const me = useTopic<MeTopic>("me");
  const apps = useTopic<AppsTopic>("apps");
  const [user, setUser] = useState("");
  useEffect(() => {
    fetch("/api/whoami").then((r) => (r.ok ? r.json() : null)).then((u) => u && setUser(u.name)).catch(() => {});
  }, []);

  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {/* The hero row: three cards side by side on desktop; on phones one row that you swipe through,
          snapping card by card (native scroll, so it follows the finger at full frame rate). */}
      <div className="snap-row -mx-4 flex scroll-px-4 gap-3 overflow-x-auto px-4 pb-1 sm:-mx-6 sm:scroll-px-6 sm:px-6 md:-mx-8 md:scroll-px-8 md:px-8 lg:contents">
        {(me?.ok && me.home
          ? [<GreetingCard key="g" me={me} user={user} />, <WeatherCard key="w" me={me} />, <GlobeCard key="o" me={me} />]
          : [0, 1, 2].map((i) => <Skeleton key={i} className="h-full" />)
        ).map((card, i) => (
          <div key={i} className="page-in flex w-[86%] shrink-0 flex-col sm:w-[60%] md:w-[46%] lg:col-span-4 lg:w-auto [&>*]:flex-1"
            style={{ animationDelay: `${i * 25}ms` }}>
            {card}
          </div>
        ))}
      </div>
      {apps?.ok ? <Portal data={apps} /> : <Skeleton className="lg:col-span-12" h={480} />}
      <MediaRow />
    </div>
  );
}
