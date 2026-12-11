// The portal, laid out like the old board: one large frame "// 内网服务（外部访问需 VPN）" holding a
// uniform grid of square app tiles (name, big icon, status dot), and on the right the small frames
// "// 公网服务" and "// 个人". Key information from inside an app (topic "appinfo") appears in a card
// that springs open when the pointer rests on its tile (or the tile has keyboard focus), so the grid
// itself stays calm and even. Every tile opens its app; internal pages (href "/…") open in place.
//
// Smoothness: hover, press and the card's pop are CSS transitions on transform/opacity, so they run
// on the compositor. The card waits for the pointer to rest 120 ms, so sweeping across the grid
// does not mount and unmount a dozen cards (that sweep used to stall a frame for ~250 ms).
import { type CSSProperties, useEffect, useRef, useState, type FocusEvent, type MouseEvent, type ReactNode } from "react";
import { motion } from "motion/react";
import { Num } from "../components/Num";
import { useAdmin } from "../lib/admin";
import { spring } from "../lib/motion";
import { navigate } from "../lib/router";
import { useTopic } from "../lib/stream";
import type { App, AppInfo, AppInfoTopic, AppsTopic } from "../lib/types";

const col = (c: string) => `var(--color-${c})`;
const TONE: Record<string, string> = { ok: "text-green", warn: "text-amber", bad: "text-red" };
const SIDE = ["public", "personal"]; // groups shown in the small frames on the right

function open(e: MouseEvent, href: string) {
  if (href.startsWith("/")) {
    e.preventDefault();
    navigate(href);
  }
}

// Big numbers stay short: 111568 -> 111.6k.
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

// Square tile, as on the old board, with the app's key numbers inside: a header line (small
// icon, name, status dot), the main number in the middle (or the big icon for apps without an
// integration) and two smaller numbers at the bottom. Hovering opens the full card (Peek); on a touch
// screen a long press does (a tap still opens the app), and a touch anywhere else closes it.
function Tile({ app, color, info, fill = false }: { app: App; color: string; info?: AppInfo; fill?: boolean }) {
  const [peek, setPeek] = useState(false);
  const [align, setAlign] = useState<"left" | "center" | "right">("center");
  const timer = useRef(0);
  const wrap = useRef<HTMLDivElement>(null);
  const press = useRef<{ x: number; y: number; t: number; long: boolean } | null>(null);
  useEffect(() => () => { clearTimeout(timer.current); clearTimeout(press.current?.t); }, []);
  useEffect(() => {
    if (!peek) return;
    const onDown = (e: PointerEvent) => {
      if (e.pointerType !== "mouse" && !wrap.current?.contains(e.target as Node)) hide();
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [peek]);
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
  const m = info?.metrics ?? [];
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
  const value = (x: (typeof m)[number]) =>
    typeof x.value === "number" ? <Num value={x.value} format={(v) => compact(v, Number.isInteger(x.value))} /> : <span className="num">{x.value}</span>;
  return (
    <div ref={wrap} className={`relative ${fill ? "h-full" : ""} ${peek ? "z-30" : ""}`}
      onPointerEnter={(e) => e.pointerType === "mouse" && show(e.currentTarget, 120)}
      onPointerLeave={(e) => e.pointerType === "mouse" && hide()}
      onPointerDown={(e) => {
        if (e.pointerType !== "touch") return;
        const el = e.currentTarget;
        clearTimeout(press.current?.t);
        press.current = { x: e.clientX, y: e.clientY, long: false, t: window.setTimeout(() => {
          if (press.current) press.current.long = true;
          show(el, 0);
        }, 450) };
      }}
      onPointerMove={(e) => {
        const p = press.current;
        if (p && !p.long && Math.hypot(e.clientX - p.x, e.clientY - p.y) > 10) { clearTimeout(p.t); press.current = null; }
      }}
      onPointerUp={() => clearTimeout(press.current?.t)}
      onPointerCancel={() => { clearTimeout(press.current?.t); press.current = null; }}>
      <a
        href={app.href} target={app.href.startsWith("/") ? undefined : "_blank"} rel="noopener"
        onClick={(e) => {
          if (press.current?.long) { // the long press showed the card: this is not a tap
            e.preventDefault();
            press.current = null;
            return;
          }
          press.current = null;
          open(e, app.href);
        }}
        onFocus={(e: FocusEvent<HTMLAnchorElement>) => e.currentTarget.matches(":focus-visible") && show(e.currentTarget, 0)}
        onBlur={hide}
        onKeyDown={(e) => e.key === "Escape" && hide()}
        aria-describedby={peek ? `peek-${app.id}` : undefined}
        onContextMenu={(e) => press.current && e.preventDefault()}
        className={`card lift tile flex min-w-0 flex-col gap-1 overflow-hidden p-2.5 [-webkit-touch-callout:none] ${fill ? "h-full min-h-[104px]" : "aspect-square"}`}
      >
        {/* The status dot sits on the icon so the name has the whole row, and wraps to a second line
            instead of being cut (QA M5: "AdGuard A" and "AdGuard B" both read "AdGuard…"). */}
        <div className="flex min-w-0 items-center gap-1">
          <span className="relative shrink-0">
            <img src={app.icon} alt="" loading="lazy" className="tile-icon block h-[18px] w-[18px] object-contain" />
            {s && <span className={`absolute -top-1 -left-1 h-2 w-2 rounded-full ring-2 ring-bg ${s.up ? "bg-green shadow-[0_0_6px_var(--color-green)]" : "bg-red shadow-[0_0_6px_var(--color-red)]"}`} />}
          </span>
          <span className="line-clamp-2 min-w-0 flex-1 text-[12px] tracking-tight text-blue [overflow-wrap:anywhere]">{app.name}</span>
        </div>
        {m.length ? (
          // Only the key number on the tile; everything else is in the card that opens on hover.
          <div className="flex min-w-0 flex-1 flex-col items-start justify-center">
            <div className={`max-w-full truncate leading-tight font-semibold ${typeof m[0].value === "string" && m[0].value.length > 4 ? "text-[17px]" : "text-[24px]"} ${m[0].tone ? TONE[m[0].tone] : "text-ink"}`}
              style={m[0].tone ? undefined : { textShadow: `0 0 12px ${color}` }}>
              {value(m[0])}{m[0].unit && <span className="ml-0.5 text-[11px] font-normal text-muted">{m[0].unit}</span>}
            </div>
            <div className="max-w-full truncate text-[11px] text-faint">{m[0].label}</div>
          </div>
        ) : info?.error ? (
          <div className="flex flex-1 items-center text-[10px] text-amber">$ {info.error}</div>
        ) : (
          <>
            <div className="flex flex-1 items-center justify-center">
              <img src={app.icon} alt="" loading="lazy" className={`tile-icon object-contain ${fill ? "h-12 w-12" : "h-[44%] w-[44%]"}`}
                style={{ filter: `drop-shadow(0 6px 14px ${color})` }} />
            </div>
            <div className="line-clamp-2 text-center text-[10px] text-faint [overflow-wrap:anywhere]">{app.title}</div>
          </>
        )}
      </a>
      {peek && <div id={`peek-${app.id}`}><Peek app={app} info={info} color={color} align={align} /></div>}
    </div>
  );
}

// A framed group with its `// label` chip on the border, like the old board's sections.
function Frame({ label, aside, children, className = "", style }: { label: string; aside?: string; children: ReactNode; className?: string; style?: CSSProperties }) {
  return (
    <section className={`card relative mt-2 min-w-0 p-4 pt-6 ${className}`} style={style}>
      <span className="chip">{label}</span>
      {aside && <span className="num absolute top-2 right-4 text-[11px] text-faint">{aside}</span>}
      {children}
    </section>
  );
}

// Columns for n square tiles in a box `width` wide: any count whose tiles stay between 118 and 168 px,
// preferring one that leaves the last row full (32 tiles -> 8 per row), then the most columns.
function useColumns(n: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [cols, setCols] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const pick = () => {
      const w = el.clientWidth, gap = 12;
      const fits = (c: number) => (w - gap * (c - 1)) / c;
      let best = Math.max(1, Math.floor((w + gap) / (118 + gap))), bestHole = Infinity;
      for (let c = best; c >= 1 && fits(c) <= 168; c--) {
        const hole = (c - (n % c)) % c;
        if (hole < bestHole) { best = c; bestHole = hole; }
        if (hole === 0) break;
      }
      setCols(best);
    };
    pick();
    const ro = new ResizeObserver(pick);
    ro.observe(el);
    return () => ro.disconnect();
  }, [n]);
  // Cells left empty in the last row (the last tile is widened over them).
  const hole = cols ? (cols - (n % cols)) % cols : 0;
  return { ref, hole, style: { gridTemplateColumns: cols ? `repeat(${cols}, minmax(0, 1fr))` : "repeat(auto-fill, minmax(118px, 1fr))" } };
}

export function Portal({ data }: { data: AppsTopic }) {
  const info = useTopic<AppInfoTopic>("appinfo")?.apps ?? {};
  const { eligible } = useAdmin();
  const colors = Object.fromEntries(data.groups.map((g) => [g.id, col(g.color)]));
  const apps = data.apps.filter((a) => a.audience !== "group" || eligible);
  const internal = apps.filter((a) => !SIDE.includes(a.group));
  const up = internal.filter((a) => a.status?.up).length, checked = internal.filter((a) => a.status).length;
  const side = data.groups.filter((g) => SIDE.includes(g.id));
  const grid = useColumns(internal.length);

  return (
    <>
      <Frame label="// 内网服务（外部访问需 VPN）" aside={`${up}/${checked} 在线`} className="lg:col-span-10">
        <div ref={grid.ref} className="grid gap-3" style={grid.style}>
          {internal.map((a, i) => {
            const last = i === internal.length - 1 && grid.hole > 0;
            const tile = <Tile key={a.id} app={a} color={colors[a.group]} info={info[a.id]} fill={last} />;
            return last ? <div key={a.id} style={{ gridColumn: `span ${grid.hole + 1}` }}>{tile}</div> : tile;
          })}
        </div>
      </Frame>
      {/* The side column is as tall as the internal frame (grid stretch) and one tile wide on desktop.
          Each small group takes a share of that height by its number of tiles, and its tiles stretch to
          fill the frame: no empty tracks and no space left under the last group. */}
      <div className="flex min-w-0 flex-col gap-4 lg:col-span-2">
        {side.map((g) => {
          const list = apps.filter((a) => a.group === g.id);
          return (
            <Frame key={g.id} label={`// ${g.id === "public" ? "公网服务" : g.name}`} className="flex flex-col" style={{ flexGrow: Math.max(list.length, 1) }}>
              <div className={`grid flex-1 gap-3 ${list.length > 1 ? "grid-cols-2 lg:grid-cols-1" : "grid-cols-1"}`} style={{ gridAutoRows: "minmax(104px, 1fr)" }}>
                {list.map((a) => <Tile key={a.id} app={a} color={colors[a.group]} info={info[a.id]} fill />)}
              </div>
            </Frame>
          );
        })}
      </div>
    </>
  );
}
