// Home page: health per group and the app launcher. Data: topic "apps" (catalogue from
// backend/apps.json plus a health check of every app every 30 s).
import { useMemo, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Card, spotlight } from "../components/Card";
import { Num } from "../components/Num";
import { Segmented } from "../components/Segmented";
import { IconArrow } from "../components/icons";
import { spring } from "../lib/motion";
import type { App, AppsTopic } from "../lib/types";

const col = (c: string) => `var(--color-${c})`;

function Spark({ history, color }: { history: (number | null)[]; color: string }) {
  if (history.length < 2) return null;
  const vals = history.map((v) => v ?? 0);
  const max = Math.max(50, ...vals);
  const W = 100, H = 28;
  const d = vals.map((v, i) => `${i ? "L" : "M"}${(i / (vals.length - 1)) * W},${H - (v / max) * (H - 4) - 2}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-7 w-full">
      <motion.path d={d} fill="none" stroke={color} strokeWidth="1.6" vectorEffect="non-scaling-stroke"
        initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.8 }} />
      {history.map((v, i) => v === null && <circle key={i} cx={(i / (vals.length - 1)) * W} cy={H - 3} r="2" fill="var(--color-red)" />)}
    </svg>
  );
}

// ---------------------------------------------------------------- health per group

export function HealthCard({ data }: { data: AppsTopic }) {
  const groups = data.groups.map((g) => {
    const apps = data.apps.filter((a) => a.group === g.id && a.status);
    return { ...g, apps, up: apps.filter((a) => a.status!.up).length };
  }).filter((g) => g.apps.length);
  const down = data.apps.filter((a) => a.status && !a.status.up);

  return (
    <Card id="health" label="health // apps" className="lg:col-span-12"
      aside={
        <span className="flex items-baseline gap-1.5 text-[13px] whitespace-nowrap text-muted">
          <Num value={data.up} className="text-[18px] font-semibold text-ink" />
          <span className="num">/ {data.checked}</span> 在线
          {down.length > 0 && (
            <span className="ml-2 rounded-full bg-red/15 px-2 py-0.5 text-[11px] text-red">
              {down.slice(0, 3).map((a) => a.name).join("、")}{down.length > 3 ? ` 等 ${down.length} 个` : ""}离线
            </span>
          )}
        </span>
      }>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {groups.map((g, gi) => (
          <div key={g.id} className="inner px-3 py-2.5">
            <div className="flex items-center gap-2 text-[12px]">
              <span className="h-2 w-2 rounded-full" style={{ background: col(g.color) }} />
              <span className="text-muted">{g.name}</span>
              {g.up === g.apps.length && <span className="ml-auto text-[11px] text-green">✓</span>}
            </div>
            <div className="num mt-1 text-[15px] text-ink">
              {g.up} <span className="text-[12px] text-faint">of {g.apps.length}</span>
            </div>
            <div className="mt-2 flex gap-[3px]">
              {g.apps.map((a, i) => (
                <motion.span key={a.id} title={`${a.name}${a.status!.up ? ` · ${a.status!.ms} ms` : " · 离线"}`}
                  className="h-1.5 flex-1 rounded-full" style={{ background: a.status!.up ? col(g.color) : "var(--color-red)", originX: 0 }}
                  initial={{ scaleX: 0, opacity: 0 }} animate={{ scaleX: 1, opacity: 1 }}
                  transition={{ ...spring.soft, delay: 0.1 + gi * 0.06 + i * 0.03 }} />
              ))}
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- launcher

function Tile({ app, color }: { app: App; color: string }) {
  const s = app.status;
  return (
    <motion.a
      layout
      href={app.href}
      target="_blank"
      rel="noopener"
      title={app.desc || app.title}
      initial={{ opacity: 0, scale: 0.9, y: 12 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.9, transition: { duration: 0.15 } }}
      whileHover="hover"
      whileTap={{ scale: 0.96 }}
      transition={spring.layout}
      onPointerMove={spotlight}
      className="card group flex items-center gap-3 p-3 pr-4"
      style={{ borderRadius: 18 }}
    >
      <motion.div
        variants={{ hover: { scale: 1.12, rotate: -5 } }}
        transition={spring.bouncy}
        className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-[13px] border border-line bg-white/[0.04]"
        style={{ boxShadow: `0 6px 18px -8px ${color}` }}
      >
        <img src={app.icon} alt="" loading="lazy" className="h-7 w-7 object-contain" />
        {s && (
          <span className="absolute -right-0.5 -bottom-0.5 flex h-3 w-3 items-center justify-center rounded-full bg-[#120d26]">
            <span className={`h-2 w-2 rounded-full ${s.up ? "bg-green" : "bg-red"}`} />
          </span>
        )}
      </motion.div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5">
          <span className="truncate text-[14px] font-medium text-ink">{app.name}</span>
          <IconArrow size={13} className="shrink-0 text-faint opacity-0 transition group-hover:opacity-100" />
        </div>
        <div className="truncate text-[12px] text-faint">{app.title}</div>
      </div>
      {s && <span className={`num shrink-0 text-[11px] ${s.up ? "text-faint" : "text-red"}`}>{s.up ? `${s.ms}ms` : "离线"}</span>}
    </motion.a>
  );
}

export function AppsCard({ data }: { data: AppsTopic }) {
  const [group, setGroup] = useState("all");
  const colors = useMemo(() => Object.fromEntries(data.groups.map((g) => [g.id, col(g.color)])), [data.groups]);
  const shown = data.apps.filter((a) => group === "all" || a.group === group);
  const options = [
    { value: "all", label: "全部", count: data.apps.length },
    ...data.groups.map((g) => ({ value: g.id, label: g.name, count: data.apps.filter((a) => a.group === g.id).length })),
  ];
  const slow = data.apps.filter((a) => a.status?.up).sort((a, b) => (b.status!.ms ?? 0) - (a.status!.ms ?? 0)).slice(0, 8);

  const detail = (
    <div className="grid gap-2 sm:grid-cols-2">
      <div className="label sm:col-span-2">最近 30 次检查的响应时间（红点 = 离线）</div>
      {data.apps.filter((a) => a.status).map((a) => (
        <div key={a.id} className="inner flex items-center gap-3 px-3 py-2">
          <img src={a.icon} alt="" className="h-6 w-6 object-contain" />
          <span className="w-28 truncate text-[13px]">{a.name}</span>
          <div className="flex-1"><Spark history={a.status!.history} color={colors[a.group]} /></div>
          <span className="num w-14 text-right text-[11px] text-faint">{a.status!.up ? `${a.status!.ms}ms` : "离线"}</span>
        </div>
      ))}
    </div>
  );

  return (
    <Card id="apps" label="apps // launcher" className="lg:col-span-12" detail={detail} detailTitle="apps // latency"
      aside={<span className="hidden text-[11px] text-faint sm:inline">最慢：{slow.slice(0, 3).map((a) => `${a.name} ${a.status!.ms}ms`).join(" · ")}</span>}>
      <div onClick={(e) => e.stopPropagation()} className="-mx-1 flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3 px-1">
          <Segmented id="apps" value={group} options={options} onChange={setGroup} />
          <span className="text-[12px] text-faint">点卡片标题栏看各应用响应时间曲线 · ⌘K 搜索</span>
        </div>
        <motion.div layout className="grid grid-cols-1 gap-2.5 px-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
          <AnimatePresence mode="popLayout">
            {shown.map((a) => <Tile key={a.id} app={a} color={colors[a.group]} />)}
          </AnimatePresence>
        </motion.div>
      </div>
    </Card>
  );
}
