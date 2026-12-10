// The 3D globe from the old map card (homelab k3s/platform/73-map.yaml), now native: the cities
// light up in order (RKV → NBO → AKL → LIM), then dashed arcs flow from each to the next, while the
// globe turns slowly. globe.gl (three.js) is loaded lazily so it never delays the first paint;
// textures are served from /globe (copied from three-globe 2.45.6, sha384 checked).
import { useEffect, useRef, useState } from "react";
import { motion } from "motion/react";
import { Card } from "../components/Card";
import { Digits } from "../components/Num";
import { WeatherIcon } from "../components/icons";
import type { MeTopic } from "../lib/types";
import { offsetHours, partsIn, useNow } from "./weather";

type Place = { name: string; city: string; key: string; lat: number; lng: number; rgb: string };
const PLACES: Place[] = [
  { name: "RKV", city: "雷克雅未克", key: "Reykjavik", lat: 64.15, lng: -21.94, rgb: "117,158,255" },
  { name: "NBO", city: "内罗毕", key: "Nairobi", lat: -1.29, lng: 36.82, rgb: "255,180,84" },
  { name: "AKL", city: "奥克兰", key: "Auckland", lat: -36.85, lng: 174.76, rgb: "135,113,246" },
  { name: "LIM", city: "利马", key: "Lima", lat: -12.05, lng: -77.04, rgb: "236,140,255" },
];
const ARCS = PLACES.slice(0, -1).map((p, i) => {
  const q = PLACES[i + 1];
  return { startLat: p.lat, startLng: p.lng, endLat: q.lat, endLng: q.lng, from: p.rgb, to: q.rgb };
});
const LIGHT_STEP = 900, ARC_STEP = 700;

export function GlobeCard({ me, className = "" }: { me: MeTopic; className?: string }) {
  const now = useNow(1000);
  const box = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "ready" | "failed" | "stale">("loading");

  useEffect(() => {
    let disposed = false;
    const timers: number[] = [];
    let cleanup = () => {};
    // Building the WebGL scene blocks the main thread for ~150 ms. Start it after the page's entry
    // animation (0.3 s) once the browser is idle, so that animation never stutters.
    const idle = (fn: () => void) =>
      "requestIdleCallback" in window ? window.requestIdleCallback(fn, { timeout: 1200 }) : globalThis.setTimeout(fn, 0);
    const wait = new Promise<void>((done) => timers.push(window.setTimeout(() => idle(done), 320)));
    wait.then(() => (disposed ? Promise.reject(new Error("disposed")) : import("globe.gl")))
      .then(({ default: Globe }) => {
        if (disposed || !box.current) return;
        const el = box.current;
        const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
        // globe.gl's typings lag its API; the chain below is its documented interface.
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        const g: any = new (Globe as any)(el, { animateIn: !still })
          .backgroundColor("rgba(0,0,0,0)")
          .globeImageUrl("/globe/earth-night.jpg")
          .bumpImageUrl("/globe/earth-topology.png")
          .showAtmosphere(true)
          .atmosphereColor("#7c8cff")
          .atmosphereAltitude(0.22)
          .pointsData([]).pointColor((p: Place) => `rgb(${p.rgb})`).pointAltitude(0.03).pointRadius(0.5)
          .ringsData([]).ringColor((p: Place) => (t: number) => `rgba(${p.rgb},${1 - t})`)
          .ringMaxRadius(9).ringPropagationSpeed(2).ringRepeatPeriod(1400)
          .labelsData([]).labelText((p: Place) => p.name).labelColor((p: Place) => `rgba(${p.rgb},0.95)`)
          .labelSize(3.2).labelDotRadius(0).labelAltitude(0.045).labelResolution(2)
          .arcsData([]).arcColor((a: (typeof ARCS)[0]) => [`rgba(${a.from},0.9)`, `rgba(${a.to},0.9)`])
          .arcStroke(0.55).arcAltitudeAutoScale(0.45).arcDashLength(0.9).arcDashGap(0.08).arcDashAnimateTime(4000);
        g.renderer().setPixelRatio(Math.min(devicePixelRatio || 1, 1.5));
        g.pointOfView({ lat: PLACES[0].lat + 4, lng: PLACES[0].lng - 4, altitude: 1.9 }, 0);
        const c = g.controls();
        c.enableZoom = false;
        c.enablePan = false;
        c.autoRotate = !still;
        c.autoRotateSpeed = 0.5;
        // OrbitControls sets touch-action to none. On touch-first devices the canvas
        // needs to pass vertical and horizontal gestures to the native scroll containers.
        const coarse = matchMedia("(pointer: coarse)");
        const syncPointer = () => {
          c.enableRotate = !coarse.matches;
          c.domElement.style.touchAction = coarse.matches ? "auto" : "none";
        };
        syncPointer();
        coarse.addEventListener("change", syncPointer);
        const show = (lit: Place[], arcs: typeof ARCS) => g.pointsData(lit).ringsData(lit).labelsData(lit).arcsData(arcs);
        if (still) show(PLACES, ARCS);
        else {
          PLACES.forEach((_, i) => timers.push(window.setTimeout(() => show(PLACES.slice(0, i + 1), []), 400 + i * LIGHT_STEP)));
          const at = 400 + PLACES.length * LIGHT_STEP;
          ARCS.forEach((_, i) => timers.push(window.setTimeout(() => show(PLACES, ARCS.slice(0, i + 1)), at + i * ARC_STEP)));
        }
        const fit = () => g.width(el.clientWidth).height(el.clientHeight);
        fit();
        const ro = new ResizeObserver(fit);
        ro.observe(el);
        // Pause rendering while the card is off screen: no GPU work for an invisible globe.
        const io = new IntersectionObserver(([e]) => (e.isIntersecting ? g.resumeAnimation() : g.pauseAnimation()));
        io.observe(el);
        setState("ready");
        cleanup = () => {
          coarse.removeEventListener("change", syncPointer);
          ro.disconnect();
          io.disconnect();
          g._destructor?.();
          el.replaceChildren();
        };
      })
      // A tab opened before a deploy asks for a chunk that no longer exists; that is not a WebGL
      // problem, so say so and offer a reload (main.tsx also reloads once on vite:preloadError).
      .catch((err: unknown) => !disposed && setState(isStaleChunk(err) ? "stale" : "failed"));
    return () => {
      disposed = true;
      timers.forEach(clearTimeout);
      cleanup();
    };
  }, []);

  return (
    <Card id="globe" label="geo // rkv · nbo · akl · lim" className={className}
      aside={<span className="text-[11px] text-faint pointer-coarse:invisible">拖动旋转</span>}>
      <div className="relative -mx-5 -mb-5 min-h-[290px] flex-1 overflow-hidden rounded-b-[10px]">
        <motion.div ref={box} className="absolute inset-0 pointer-fine:cursor-grab pointer-fine:active:cursor-grabbing"
          initial={{ opacity: 0, scale: 0.92 }} animate={{ opacity: state === "ready" ? 1 : 0, scale: state === "ready" ? 1 : 0.92 }}
          transition={{ type: "spring", stiffness: 120, damping: 20 }} />
        {state !== "ready" && (
          <div className="num absolute inset-0 flex items-center justify-center text-[12px] text-faint">
            {state === "loading" ? "$ start globe…" : state === "stale" ? (
              <button type="button" className="btn pointer-events-auto" onClick={() => location.reload()}>
                $ 看板已更新，点这里刷新
              </button>
            ) : "$ globe unavailable (WebGL)"}
          </div>
        )}
        <div className="pointer-events-none absolute right-3 bottom-3 left-3 grid grid-cols-2 gap-1.5">
          {PLACES.map((p) => {
            const c = p.key === me.home.name
              ? { tz: me.home.tz, current: me.home.current }
              : me.cities.find((x) => x.name === p.key);
            if (!c) return null;
            const t = partsIn(c.tz, now);
            const diff = offsetHours(c.tz, now) - offsetHours(me.home.tz, now);
            return (
              <div key={p.name} className="flex items-center gap-2 min-w-0 rounded-lg border border-line bg-[#0e0b1c]/80 px-2 py-1.5 text-[11px]">
                <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: `rgb(${p.rgb})`, boxShadow: `0 0 6px rgb(${p.rgb})` }} />
                <span className="whitespace-nowrap text-muted">{p.city}</span>
                {diff !== 0 && <span className="num hidden text-faint 2xl:inline">{diff > 0 ? "+" : ""}{diff}h</span>}
                <Digits text={`${t.h}:${t.m}`} className="ml-auto text-[13px]" />
                <WeatherIcon code={c.current.weather_code} size={14} />
                <span className="num w-7 text-right">{Math.round(c.current.temperature_2m)}°</span>
              </div>
            );
          })}
        </div>
      </div>
    </Card>
  );
}

/** True when a dynamic import failed because the chunk is gone (the tab predates a deploy). */
export function isStaleChunk(err: unknown): boolean {
  const m = err instanceof Error ? err.message : String(err);
  return /dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS/i.test(m);
}
