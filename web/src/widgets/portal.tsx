// Compact links retain the app status and the pointer/keyboard detail card.
import { useEffect, useRef, useState, type FocusEvent } from "react";
import { motion } from "motion/react";
import { Num } from "../components/Num";
import { useAdmin } from "../lib/admin";
import { spring } from "../lib/motion";
import { followRoute } from "../lib/router";
import { useTopic } from "../lib/stream";
import type { App, AppInfo, AppInfoTopic, AppsTopic } from "../lib/types";

const col = (c: string) => `var(--color-${c})`;
const TONE: Record<string, string> = { ok: "text-green", warn: "text-amber", bad: "text-red" };
const SIDE = ["public", "personal"];

function compact(v: number, integer: boolean) {
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
  if (a >= 1e4) return `${(v / 1e3).toFixed(1)}k`;
  return integer ? Math.round(v).toLocaleString() : v.toFixed(1);
}

function Spark({ data, color }: { data: number[]; color: string }) {
  if (data.length < 2) return null;
  const max = Math.max(...data), min = Math.min(...data), span = max - min || 1;
  const d = data.map((v, i) => `${i ? "L" : "M"}${(i / (data.length - 1)) * 100},${28 - ((v - min) / span) * 24}`).join(" ");
  return (
    <svg viewBox="0 0 100 30" preserveAspectRatio="none" className="h-8 w-full">
      <path d={`${d} L100,30 L0,30 Z`} fill={color} opacity={0.14} />
      <motion.path d={d} fill="none" stroke={color} strokeWidth="1.6" vectorEffect="non-scaling-stroke"
        initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.7 }} />
    </svg>
  );
}

// The card that springs open above a tile: description, key numbers, capacity or trend, recent items.
function Peek({ app, info, color, align }: { app: App; info?: AppInfo; color: string; align: "left" | "center" | "right" }) {
  const s = app.status;
  return (
    <div
      role="tooltip"
      className={`card pop pointer-events-none absolute bottom-[calc(100%+10px)] z-30 w-[340px] p-5 text-left ${align === "left" ? "left-0" : align === "right" ? "right-0" : "left-1/2"}`}
      style={{ background: "#140f2a", ["--px" as string]: align === "center" ? "-50%" : "0px",
        ["--origin" as string]: align === "left" ? "15% 100%" : align === "right" ? "85% 100%" : "50% 100%" }}
    >
      <div className="flex items-center gap-2">
        <span className="text-[15px] text-blue">{app.name}</span>
        {s && <span className={`num text-[11px] ${s.up ? "text-green" : "text-red"}`}>{s.up ? `● ${s.ms} ms` : "● 离线"}</span>}
      </div>
      <div className="mt-0.5 text-[12px] text-muted">{[app.title, app.desc].filter(Boolean).join(" · ")}</div>
      {info?.error && !info.metrics?.length && <div className="mt-3 text-[12px] text-amber">$ {info.error}</div>}
      {!!info?.metrics?.length && (
        <div className="mt-4 grid grid-cols-3 gap-3">
          {info.metrics.slice(0, 3).map((m) => (
            <div key={m.label} className="min-w-0">
              <div className={`truncate text-[22px] leading-tight font-semibold ${m.tone ? TONE[m.tone] : "text-ink"}`}>
                {typeof m.value === "number" ? <Num value={m.value} format={(v) => compact(v, Number.isInteger(m.value))} /> : <span className="num">{m.value}</span>}
                {m.unit && <span className="ml-0.5 text-[11px] font-normal text-muted">{m.unit}</span>}
              </div>
              <div className="truncate text-[11px] text-faint">{m.label}</div>
            </div>
          ))}
        </div>
      )}
      {info?.bar && (
        <div className="mt-3">
          <div className="flex justify-between gap-2 text-[10px] text-faint"><span className="truncate">{info.bar.label}</span>
            <span className="num">{Math.round(info.bar.value * 100)}%</span></div>
          <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-white/[0.07]">
            <motion.div className="h-full rounded-full" style={{ background: info.bar.value > 0.85 ? "var(--color-red)" : color, originX: 0 }}
              initial={{ scaleX: 0 }} animate={{ scaleX: info.bar.value }} transition={spring.soft} />
          </div>
        </div>
      )}
      {!info?.bar && !!info?.spark?.length && <div className="mt-2"><Spark data={info.spark} color={color} /></div>}
      {!!info?.items?.length && (
        <div className="mt-2 flex flex-col">
          {info.items.slice(0, 3).map((it, i) => (
            <div key={it.title + i} className="flex h-7 min-w-0 items-center gap-2 border-t border-dashed border-line text-[12px]">
              <span className="max-w-[45%] shrink-0 truncate text-ink">{it.title}</span>
              {it.sub && <span className="truncate text-faint">{it.sub}</span>}
              {it.right && <span className="num ml-auto shrink-0 text-muted">{it.right}</span>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Tile({ app, color, info }: { app: App; color: string; info?: AppInfo }) {
  const [peek, setPeek] = useState(false);
  const [align, setAlign] = useState<"left" | "center" | "right">("center");
  const timer = useRef(0);
  useEffect(() => () => clearTimeout(timer.current), []);
  // Esc closes the card wherever focus is, so a mouse user can dismiss it without moving the pointer
  // (WCAG 1.4.13).
  useEffect(() => {
    if (!peek) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        clearTimeout(timer.current);
        setPeek(false);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [peek]);
  const s = app.status;
  // Keep the 340 px card on screen: tiles near an edge of their frame open it aligned to that edge.
  const show = (el: HTMLElement, delay: number) => {
    const r = el.getBoundingClientRect(), mid = (r.left + r.right) / 2;
    const f = (el.closest("section") ?? document.body).getBoundingClientRect();
    // The narrow side column is no guide near the window's edge: there the window decides.
    const vw = window.innerWidth;
    setAlign(r.left + 340 > vw - 8 ? "right" : r.right - 340 < 8 ? "left" : mid - f.left < 180 ? "left" : f.right - mid < 180 ? "right" : "center");
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setPeek(true), delay);
  };
  const hide = () => {
    clearTimeout(timer.current);
    setPeek(false);
  };
  return (
    <div className={`relative min-w-0 ${peek ? "z-30" : ""}`}
      onPointerEnter={(e) => e.pointerType === "mouse" && show(e.currentTarget, 120)} onPointerLeave={hide}>
      <a
        href={app.href} target={app.href.startsWith("/") ? undefined : "_blank"} rel="noopener"
        onClick={(e) => { if (app.href.startsWith("/")) followRoute(e); }}
        onFocus={(e: FocusEvent<HTMLAnchorElement>) => e.currentTarget.matches(":focus-visible") && show(e.currentTarget, 0)}
        onBlur={hide}
        onKeyDown={(e) => e.key === "Escape" && hide()}
        aria-describedby={peek ? `peek-${app.id}` : undefined}
        className="inner lift flex h-full min-h-11 items-center gap-1.5 px-1.5 py-1.5 sm:px-2"
      >
        <img src={app.icon} alt="" loading="lazy" className="tile-icon h-[18px] w-[18px] shrink-0 object-contain" />
        <span className="min-w-0 flex-1 [overflow-wrap:anywhere] font-sans text-[11.5px] leading-tight text-ink">{app.name}</span>
        {s && <span aria-label={s.up ? "在线" : "离线"} role="img" className={`absolute top-1.5 right-1.5 h-1.5 w-1.5 shrink-0 rounded-full sm:static ${s.up ? "bg-green" : "bg-red"}`} />}
      </a>
      {peek && <div id={`peek-${app.id}`}><Peek app={app} info={info} color={color} align={align} /></div>}
    </div>
  );
}

export function Portal({ data }: { data: AppsTopic }) {
  const info = useTopic<AppInfoTopic>("appinfo")?.apps ?? {};
  const { eligible } = useAdmin();
  const colors = Object.fromEntries(data.groups.map((g) => [g.id, col(g.color)]));
  const apps = data.apps.filter((a) => a.audience !== "group" || eligible);
  const internal = apps.filter((a) => !SIDE.includes(a.group));
  const other = apps.filter((a) => SIDE.includes(a.group));
  const up = internal.filter((a) => a.status?.up).length;
  const checked = internal.filter((a) => a.status).length;

  return (
    <div className="card grid gap-3 p-2.5 sm:p-4">
      <section aria-labelledby="portal-internal">
        <div className="mb-2 flex items-baseline justify-between gap-2">
          <h2 id="portal-internal" className="text-[13px] text-ink">内网服务 <span className="text-[11px] text-muted">· 外部访问需 VPN</span></h2>
          {checked > 0 && <span className="num text-[11px] text-faint">{up}/{checked} 在线</span>}
        </div>
        <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-5 lg:grid-cols-7 xl:grid-cols-8">
          {internal.map((app) => <Tile key={app.id} app={app} color={colors[app.group]} info={info[app.id]} />)}
        </div>
      </section>
      {other.length > 0 && <section aria-labelledby="portal-other">
        <h2 id="portal-other" className="mb-2 text-[13px] text-ink">公网与个人</h2>
        <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-5 lg:grid-cols-7 xl:grid-cols-8">
          {other.map((app) => <Tile key={app.id} app={app} color={colors[app.group]} info={info[app.id]} />)}
        </div>
      </section>}
    </div>
  );
}
