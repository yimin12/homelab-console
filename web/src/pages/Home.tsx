// 首页: who and where I am, the weather there, and every app with its health.
import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { stagger } from "../lib/motion";
import { useTopic } from "../lib/stream";
import type { AppsTopic, MeTopic } from "../lib/types";
import { CitiesCard, ForecastCard, GreetingCard, SkyCard, WeatherCard, WeekCard } from "../widgets/weather";
import { AppsCard, HealthCard } from "../widgets/apps";

function Skeleton({ className }: { className: string }) {
  return <div className={`card animate-pulse ${className}`} style={{ minHeight: 220 }} />;
}

export default function Home() {
  const me = useTopic<MeTopic>("me");
  const apps = useTopic<AppsTopic>("apps");
  const [user, setUser] = useState("");
  useEffect(() => {
    fetch("/api/whoami").then((r) => (r.ok ? r.json() : null)).then((u) => u && setUser(u.name)).catch(() => {});
  }, []);
  const meOk = me?.ok && me.home;

  return (
    <motion.div variants={stagger} initial="hidden" animate="show" className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {meOk ? (
        <>
          <GreetingCard me={me} user={user} />
          <WeatherCard me={me} />
          <SkyCard me={me} />
          <ForecastCard me={me} />
          <WeekCard me={me} />
          <CitiesCard me={me} />
        </>
      ) : (
        <>
          <Skeleton className="lg:col-span-5" /><Skeleton className="lg:col-span-4" /><Skeleton className="lg:col-span-3" />
        </>
      )}
      {apps?.ok ? (
        <>
          <HealthCard data={apps} />
          <AppsCard data={apps} />
        </>
      ) : (
        <Skeleton className="lg:col-span-12" />
      )}
    </motion.div>
  );
}
