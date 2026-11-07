// 首页 = the portal. One compact row about me (clock, weather, the globe with my cities), then every
// app grouped, with key information from inside the apps that have an integration.
import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { stagger } from "../lib/motion";
import { useTopic } from "../lib/stream";
import type { AppsTopic, MeTopic } from "../lib/types";
import { GreetingCard, WeatherCard } from "../widgets/weather";
import { GlobeCard } from "../widgets/globe";
import { Portal } from "../widgets/portal";
import { MediaRow } from "../widgets/media";

function Skeleton({ className, h = 220 }: { className: string; h?: number }) {
  return <div className={`card animate-pulse ${className}`} style={{ minHeight: h }} />;
}

export default function Home() {
  const me = useTopic<MeTopic>("me");
  const apps = useTopic<AppsTopic>("apps");
  const [user, setUser] = useState("");
  useEffect(() => {
    fetch("/api/whoami").then((r) => (r.ok ? r.json() : null)).then((u) => u && setUser(u.name)).catch(() => {});
  }, []);

  return (
    <motion.div variants={stagger} initial="hidden" animate="show" className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {me?.ok && me.home ? (
        <>
          <GreetingCard me={me} user={user} />
          <WeatherCard me={me} />
          <GlobeCard me={me} className="lg:col-span-4" />
        </>
      ) : (
        <>
          <Skeleton className="lg:col-span-4" /><Skeleton className="lg:col-span-4" /><Skeleton className="lg:col-span-4" />
        </>
      )}
      {apps?.ok ? <Portal data={apps} /> : <Skeleton className="lg:col-span-12" h={480} />}
      <MediaRow />
    </motion.div>
  );
}
