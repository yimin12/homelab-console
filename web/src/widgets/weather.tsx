// Home page: who and where I am, and the weather there. Data: topic "me" (Open-Meteo forecast and
// air quality for the home city, plus the other cities), pushed by the backend every few minutes.
import { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "motion/react";
import { Card } from "../components/Card";
import { Digits, Num } from "../components/Num";
import { IconPin, WeatherIcon, WMO } from "../components/icons";
import { spring } from "../lib/motion";
import type { MeTopic } from "../lib/types";

// ---------------------------------------------------------------- time helpers

export function useNow(ms = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

function partsIn(tz: string, d: Date) {
  const f = new Intl.DateTimeFormat("en-GB", {
    timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(d);
  const g = (t: string) => f.find((p) => p.type === t)?.value ?? "00";
  return { y: +g("year"), mo: +g("month"), d: +g("day"), h: g("hour"), m: g("minute"), s: g("second") };
}
const hm = (iso?: string) => (iso ?? "").slice(11, 16);
const minutes = (iso: string) => +iso.slice(11, 13) * 60 + +iso.slice(14, 16);

function greeting(h: number) {
  return h < 5 ? "夜深了" : h < 11 ? "早上好" : h < 13 ? "中午好" : h < 18 ? "下午好" : "晚上好";
}

// Ten small segments, filled up to a fraction: the reference's "5 of 5" progress bars.
function Segments({ value, color = "var(--color-violet)", n = 10, delay = 0 }: { value: number; color?: string; n?: number; delay?: number }) {
  const filled = value * n;
  return (
    <div className="flex gap-[3px]">
      {Array.from({ length: n }, (_, i) => {
        const f = Math.max(0, Math.min(1, filled - i));
        return (
          <div key={i} className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.07]">
            <motion.div className="h-full rounded-full" style={{ background: color, originX: 0 }}
              initial={{ scaleX: 0 }} animate={{ scaleX: f }} transition={{ ...spring.soft, delay: delay + i * 0.03 }} />
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------- greeting and clock

export function GreetingCard({ me, user }: { me: MeTopic; user: string }) {
  const now = useNow(1000);
  const tz = me.home.tz;
  const p = partsIn(tz, now);
  const h = +p.h;
  const dayFrac = (h * 3600 + +p.m * 60 + +p.s) / 86400;
  const local = new Date(Date.UTC(p.y, p.mo - 1, p.d));
  const weekday = (local.getUTCDay() + 6) % 7; // Monday = 0
  const weekFrac = (weekday + dayFrac) / 7;
  const y0 = Date.UTC(p.y, 0, 1), y1 = Date.UTC(p.y + 1, 0, 1);
  const yearFrac = (local.getTime() - y0 + dayFrac * 864e5) / (y1 - y0);
  const week = Math.ceil(((local.getTime() - y0) / 864e5 + ((new Date(y0).getUTCDay() + 6) % 7) + 1) / 7);
  const date = now.toLocaleDateString("zh-CN", { timeZone: tz, month: "long", day: "numeric", weekday: "long" });
  const ns = me.home.lat >= 0 ? "N" : "S", ew = me.home.lon >= 0 ? "E" : "W";

  return (
    <Card id="greet" label={`whoami // ${me.home.name.toLowerCase()}`} className="justify-between lg:col-span-5"
      aside={<span className="num text-[11px] text-faint">第 {week} 周</span>}>
      <div>
        <div className="text-[15px] text-muted">{greeting(h)}{user ? `，${user}` : ""}</div>
        <div className="mt-1 flex items-baseline gap-2 font-semibold text-ink">
          <Digits text={`${p.h}:${p.m}`} className="text-[64px] leading-none tracking-tight sm:text-[76px]" />
          <Digits text={p.s} className="text-[22px] text-faint" />
        </div>
        <div className="mt-2 text-[15px] text-ink">{date}</div>
        <div className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-line bg-white/[0.03] px-2.5 py-1 text-[12px] text-muted">
          <IconPin size={13} className="text-violet" />
          {me.home.name}
          <span className="num text-faint">
            {Math.abs(me.home.lat).toFixed(2)}°{ns} {Math.abs(me.home.lon).toFixed(2)}°{ew}
          </span>
          <span className="text-faint">· {tz}</span>
        </div>
      </div>
      <div className="grid grid-cols-3 gap-2">
        {[
          ["今天", dayFrac, "var(--color-violet)"],
          ["本周", weekFrac, "var(--color-blue)"],
          ["今年", yearFrac, "var(--color-pink)"],
        ].map(([name, v, c], i) => (
          <div key={name as string} className="inner px-3 py-2.5">
            <div className="flex items-baseline justify-between text-[12px] text-muted">
              <span>{name as string}</span>
              <Num value={(v as number) * 100} format={(x) => `${x.toFixed(1)}%`} className="text-[12px] text-ink" />
            </div>
            <div className="mt-2"><Segments value={v as number} color={c as string} delay={0.2 + i * 0.1} /></div>
          </div>
        ))}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- weather now

function HourStrip({ me }: { me: MeTopic }) {
  const hr = me.home.hourly;
  return (
    <div className="scroll-thin flex gap-2 overflow-x-auto pb-2">
      {hr.time.map((t, i) => (
        <div key={t} className="inner flex w-16 shrink-0 flex-col items-center gap-1.5 py-3">
          <span className="num text-[11px] text-faint">{i ? hm(t) : "现在"}</span>
          <WeatherIcon code={hr.weather_code[i]} size={22} />
          <span className="num text-[14px]">{Math.round(hr.temperature_2m[i])}°</span>
          <span className="num text-[10px] text-blue">{hr.precipitation_probability[i]}%</span>
        </div>
      ))}
    </div>
  );
}

export function WeatherCard({ me }: { me: MeTopic }) {
  const c = me.home.current, d = me.home.daily;
  const facts: [string, string, number?][] = [
    ["体感", `${Math.round(c.apparent_temperature)}°`],
    ["湿度", `${c.relative_humidity_2m}%`, c.relative_humidity_2m / 100],
    ["风速", `${Math.round(c.wind_speed_10m)} km/h`, Math.min(1, c.wind_speed_10m / 50)],
    ["降水概率", `${d.precipitation_probability_max[0] ?? 0}%`, (d.precipitation_probability_max[0] ?? 0) / 100],
    ["紫外线", (d.uv_index_max[0] ?? 0).toFixed(1), Math.min(1, (d.uv_index_max[0] ?? 0) / 11)],
    ["降水量", `${c.precipitation} mm`],
  ];
  const detail = (
    <div className="flex flex-col gap-6">
      <div><div className="label mb-3">未来 24 小时</div><HourStrip me={me} /></div>
      <div>
        <div className="label mb-3">未来 7 天</div>
        <div className="grid gap-2 sm:grid-cols-2">
          {d.time.map((t, i) => (
            <div key={t} className="inner flex items-center gap-4 px-4 py-3">
              <span className="w-12 text-[13px] text-muted">{i ? new Date(t + "T12:00").toLocaleDateString("zh-CN", { weekday: "short" }) : "今天"}</span>
              <WeatherIcon code={d.weather_code[i]} size={24} />
              <span className="text-[13px]">{WMO[d.weather_code[i]] ?? "—"}</span>
              <span className="num ml-auto text-[13px]">{Math.round(d.temperature_2m_min[i])}° / {Math.round(d.temperature_2m_max[i])}°</span>
              <span className="num w-24 text-right text-[11px] text-faint">☀ {hm(d.sunrise[i])}–{hm(d.sunset[i])}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
  return (
    <Card id="weather" label="weather // now" className="lg:col-span-4" detail={detail} detailTitle={`weather // ${me.home.name.toLowerCase()}`}
      aside={<span className="text-[11px] text-faint">点开看逐小时</span>}>
      <div className="flex items-center gap-4">
        <motion.div initial={{ rotate: -20, scale: 0.6, opacity: 0 }} animate={{ rotate: 0, scale: 1, opacity: 1 }} transition={spring.bouncy}>
          <WeatherIcon code={c.weather_code} day={c.is_day === 1} size={58} />
        </motion.div>
        <div className="flex items-start font-semibold">
          <Num value={c.temperature_2m} className="text-[58px] leading-none" />
          <span className="mt-1 text-[26px] text-muted">°</span>
        </div>
        <div className="flex flex-col">
          <span className="text-[17px] text-ink">{WMO[c.weather_code] ?? "—"}</span>
          <span className="num text-[12px] text-faint">
            {Math.round(d.temperature_2m_min[0])}° / {Math.round(d.temperature_2m_max[0])}°
          </span>
        </div>
      </div>
      <div className="mt-auto grid grid-cols-3 gap-2">
        {facts.map(([k, v, frac]) => (
          <div key={k} className="inner px-3 py-2">
            <div className="text-[11px] text-faint">{k}</div>
            <div className="num mt-0.5 text-[14px] text-ink">{v}</div>
            {frac !== undefined && (
              <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-white/[0.07]">
                <motion.div className="h-full rounded-full bg-gradient-to-r from-blue to-violet" style={{ originX: 0 }}
                  initial={{ scaleX: 0 }} animate={{ scaleX: frac }} transition={{ ...spring.soft, delay: 0.25 }} />
              </div>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- sun and air

function aqiInfo(v: number): [string, string] {
  if (v <= 50) return ["优", "var(--color-green)"];
  if (v <= 100) return ["良", "var(--color-amber)"];
  if (v <= 150) return ["敏感人群不健康", "var(--color-orange)"];
  return ["不健康", "var(--color-red)"];
}

export function SkyCard({ me }: { me: MeTopic }) {
  const now = useNow(60000);
  const d = me.home.daily;
  const p = partsIn(me.home.tz, now);
  const n = +p.h * 60 + +p.m;
  const rise = minutes(d.sunrise[0]), set = minutes(d.sunset[0]);
  const f = Math.max(0, Math.min(1, (n - rise) / (set - rise)));
  const left = n > rise && n < set ? set - n : 0;
  // Sun on a half ellipse from (14,64) to (186,64).
  const ang = Math.PI * (1 - f);
  const sx = 100 + 86 * Math.cos(ang), sy = 64 - 52 * Math.sin(ang);
  const aqi = me.aqi?.us_aqi;
  const [aqiName, aqiColor] = aqi != null ? aqiInfo(aqi) : ["—", "var(--color-faint)"];

  return (
    <Card id="sky" label="sky // sun · air" className="lg:col-span-3">
      <div className="relative">
        <svg viewBox="0 0 200 72" className="w-full">
          <defs>
            <linearGradient id="arc" x1="0" x2="1">
              <stop offset="0" stopColor="#ff9f6e" /><stop offset=".5" stopColor="#ffc46b" /><stop offset="1" stopColor="#b07af5" />
            </linearGradient>
          </defs>
          <path d="M14 64 A86 52 0 0 1 186 64" fill="none" stroke="rgb(255 255 255 / .08)" strokeWidth="2" strokeDasharray="2 4" />
          <motion.path d="M14 64 A86 52 0 0 1 186 64" fill="none" stroke="url(#arc)" strokeWidth="2.5" strokeLinecap="round"
            initial={{ pathLength: 0 }} animate={{ pathLength: f }} transition={{ ...spring.soft, delay: 0.2 }} />
          <line x1="6" x2="194" y1="64" y2="64" stroke="rgb(255 255 255 / .1)" />
          <motion.circle r="6" fill="#ffc46b" initial={{ cx: 14, cy: 64 }} animate={{ cx: sx, cy: sy }}
            transition={{ ...spring.soft, delay: 0.2 }} style={{ filter: "drop-shadow(0 0 8px #ffc46b)" }} />
        </svg>
        <div className="num mt-1 flex justify-between text-[11px] text-faint">
          <span>↑ {hm(d.sunrise[0])}</span>
          <span className="text-muted">{left ? `还剩 ${Math.floor(left / 60)}h ${left % 60}m` : "已日落"}</span>
          <span>↓ {hm(d.sunset[0])}</span>
        </div>
      </div>
      <div className="inner mt-auto flex items-center gap-4 px-4 py-3">
        <svg viewBox="0 0 44 44" className="h-14 w-14 -rotate-90">
          <circle cx="22" cy="22" r="18" fill="none" stroke="rgb(255 255 255 / .08)" strokeWidth="5" />
          <motion.circle cx="22" cy="22" r="18" fill="none" stroke={aqiColor} strokeWidth="5" strokeLinecap="round"
            initial={{ pathLength: 0 }} animate={{ pathLength: Math.min(1, (aqi ?? 0) / 200) }} transition={{ ...spring.soft, delay: 0.3 }} />
        </svg>
        <div className="flex flex-col">
          <span className="text-[11px] text-faint">空气质量 US AQI</span>
          <span className="flex items-baseline gap-2">
            <Num value={aqi ?? 0} className="text-[26px] font-semibold" />
            <span className="text-[13px]" style={{ color: aqiColor }}>{aqiName}</span>
          </span>
          {me.aqi && <span className="num text-[11px] text-faint">PM2.5 {me.aqi.pm2_5}</span>}
        </div>
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- next 24 hours

export function ForecastCard({ me }: { me: MeTopic }) {
  const hr = me.home.hourly;
  const temps = hr.temperature_2m;
  const W = 600, H = 150;
  const lo = Math.min(...temps), hi = Math.max(...temps), span = Math.max(1, hi - lo);
  const pts = useMemo(() => temps.map((t, i) => [(i / (temps.length - 1)) * W, 16 + (1 - (t - lo) / span) * (H - 40)]), [temps, lo, span]);
  // Smooth curve through the points (Catmull-Rom to Bézier).
  const line = useMemo(() => {
    let d = `M${pts[0][0]},${pts[0][1]}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] ?? pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] ?? p2;
      d += ` C${p1[0] + (p2[0] - p0[0]) / 6},${p1[1] + (p2[1] - p0[1]) / 6} ${p2[0] - (p3[0] - p1[0]) / 6},${p2[1] - (p3[1] - p1[1]) / 6} ${p2[0]},${p2[1]}`;
    }
    return d;
  }, [pts]);
  const [hover, setHover] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const i = hover ?? 0;

  return (
    <Card id="forecast" label="forecast // 24h" className="lg:col-span-6"
      aside={<span className="num text-[11px] text-faint">{Math.round(lo)}° – {Math.round(hi)}°</span>}>
      <div ref={box} className="relative"
        onPointerMove={(e) => {
          const r = box.current!.getBoundingClientRect();
          setHover(Math.max(0, Math.min(temps.length - 1, Math.round(((e.clientX - r.left) / r.width) * (temps.length - 1)))));
        }}
        onPointerLeave={() => setHover(null)}>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-[150px] w-full">
          <defs>
            <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#8771f6" stopOpacity=".35" /><stop offset="1" stopColor="#8771f6" stopOpacity="0" />
            </linearGradient>
            <linearGradient id="stroke" x1="0" x2="1">
              <stop offset="0" stopColor="#6d8dff" /><stop offset=".5" stopColor="#8771f6" /><stop offset="1" stopColor="#f27fb6" />
            </linearGradient>
          </defs>
          <motion.path d={`${line} L${W},${H} L0,${H} Z`} fill="url(#area)" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.5, duration: 0.6 }} />
          <motion.path d={line} fill="none" stroke="url(#stroke)" strokeWidth="2.5" vectorEffect="non-scaling-stroke"
            initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1.2, ease: [0.22, 1, 0.36, 1] }} />
        </svg>
        {/* Labels in HTML so they do not stretch with the chart. */}
        {[0, 6, 12, 18, 24].filter((k) => k < temps.length).map((k) => (
          <span key={k} className="num pointer-events-none absolute -translate-x-1/2 -translate-y-[140%] text-[11px] text-muted"
            style={{ left: `${(pts[k][0] / W) * 100}%`, top: `${(pts[k][1] / H) * 100}%` }}>{Math.round(temps[k])}°</span>
        ))}
        {hover !== null && (
          <>
            <motion.div className="pointer-events-none absolute top-0 bottom-0 w-px bg-white/25"
              animate={{ left: `${(pts[i][0] / W) * 100}%` }} transition={spring.snappy} />
            <motion.div className="pointer-events-none absolute h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-violet shadow-[0_0_12px_#8771f6]"
              animate={{ left: `${(pts[i][0] / W) * 100}%`, top: `${(pts[i][1] / H) * 100}%` }} transition={spring.snappy} />
            <motion.div className="pointer-events-none absolute -top-2 z-10 -translate-x-1/2 -translate-y-full rounded-lg bg-[#1d1638] px-2.5 py-1.5 text-[12px] whitespace-nowrap shadow-xl"
              animate={{ left: `${Math.min(88, Math.max(12, (pts[i][0] / W) * 100))}%` }} transition={spring.snappy}>
              <span className="num text-faint">{i ? hm(hr.time[i]) : "现在"}</span>
              <span className="num ml-2 text-ink">{temps[i].toFixed(1)}°</span>
              <span className="num ml-2 text-blue">☂ {hr.precipitation_probability[i]}%</span>
            </motion.div>
          </>
        )}
      </div>
      {/* Rain chance as a dot matrix: five dots per hour, one per 20 %. */}
      <div className="flex justify-between">
        {hr.precipitation_probability.map((pp, k) => (
          <div key={k} className="flex flex-col-reverse gap-[3px]">
            {Array.from({ length: 5 }, (_, j) => (
              <motion.span key={j} className="h-[5px] w-[5px] rounded-full"
                style={{ background: j < Math.round(pp / 20) ? "var(--color-blue)" : "rgb(255 255 255 / .07)" }}
                initial={{ scale: 0 }} animate={{ scale: hover === k ? 1.5 : 1 }}
                transition={{ ...spring.bouncy, delay: hover === null ? 0.4 + k * 0.015 + j * 0.02 : 0 }} />
            ))}
          </div>
        ))}
      </div>
      <div className="num flex justify-between text-[10px] text-faint">
        {[0, 6, 12, 18, 24].filter((k) => k < hr.time.length).map((k) => <span key={k}>{k ? hm(hr.time[k]) : "现在"}</span>)}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- the week

export function WeekCard({ me }: { me: MeTopic }) {
  const d = me.home.daily;
  const lo = Math.min(...d.temperature_2m_min), hi = Math.max(...d.temperature_2m_max), span = Math.max(1, hi - lo);
  return (
    <Card id="week" label="forecast // 7d" className="lg:col-span-3">
      <div className="flex flex-1 flex-col justify-between gap-1.5">
        {d.time.map((t, i) => {
          const a = d.temperature_2m_min[i], b = d.temperature_2m_max[i];
          return (
            <div key={t} className={`grid grid-cols-[34px_22px_28px_1fr_28px] items-center gap-2 rounded-lg px-1 py-0.5 text-[12px] ${i === 0 ? "bg-white/[0.04]" : ""}`}>
              <span className={i === 0 ? "text-ink" : "text-muted"}>{i ? new Date(t + "T12:00").toLocaleDateString("zh-CN", { weekday: "short" }) : "今天"}</span>
              <WeatherIcon code={d.weather_code[i]} size={18} />
              <span className="num text-right text-faint">{Math.round(a)}°</span>
              <div className="relative h-1.5 rounded-full bg-white/[0.06]">
                <motion.div className="absolute top-0 bottom-0 rounded-full bg-gradient-to-r from-blue via-violet to-orange"
                  initial={{ left: "50%", width: 0, opacity: 0 }}
                  animate={{ left: `${((a - lo) / span) * 100}%`, width: `${Math.max(4, ((b - a) / span) * 100)}%`, opacity: 1 }}
                  transition={{ ...spring.soft, delay: 0.15 + i * 0.05 }} />
              </div>
              <span className="num text-ink">{Math.round(b)}°</span>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- other cities

export function CitiesCard({ me }: { me: MeTopic }) {
  const now = useNow(1000);
  const homeOffset = offsetHours(me.home.tz, now);
  return (
    <Card id="cities" label="world // clocks" className="lg:col-span-3">
      <div className="flex flex-1 flex-col justify-between gap-2">
        {me.cities.map((c) => {
          const p = partsIn(c.tz, now);
          const diff = offsetHours(c.tz, now) - homeOffset;
          return (
            <div key={c.name} className="inner flex items-center gap-3 px-3 py-2">
              <div className="flex min-w-0 flex-col">
                <span className="truncate text-[13px] text-ink">{c.name}</span>
                <span className="num text-[11px] text-faint">{diff >= 0 ? "+" : ""}{diff}h</span>
              </div>
              <Digits text={`${p.h}:${p.m}`} className="ml-auto text-[18px] text-violet" />
              <WeatherIcon code={c.current.weather_code} size={20} />
              <span className="num w-8 text-right text-[13px]">{Math.round(c.current.temperature_2m)}°</span>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

function offsetHours(tz: string, d: Date) {
  const p = partsIn(tz, d);
  const asUtc = Date.UTC(p.y, p.mo - 1, p.d, +p.h, +p.m, +p.s);
  return Math.round((asUtc - Math.floor(d.getTime() / 1000) * 1000) / 3600e3);
}
