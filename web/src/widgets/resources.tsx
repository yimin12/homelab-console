// 资源 page widgets: one card per physical host with its VMs/LXCs as tiles, and a sheet with one
// machine in detail (GET /api/host/<name>). Data: topic "resources" (backend/resources.py).
import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AnimatePresence, motion } from "motion/react";
import { IconClose } from "../components/icons";
import { spring } from "../lib/motion";
import type { HostDetail, ResGpu, ResMachine } from "../lib/types";
import { bytes, C, dur, Lines, rate, Spark, tone } from "./infra/kit";

const KIND: Record<ResMachine["kind"], string> = { physical: "主机", vm: "VM", lxc: "LXC" };
const pctText = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(0)}%`);

function Meter({ label, value, sub, wide = false }: { label: string; value: number | null; sub?: string; wide?: boolean }) {
  const v = value == null ? null : Math.max(0, Math.min(1, value));
  return (
    <div className={`grid ${wide ? "grid-cols-[minmax(0,40%)_minmax(0,1fr)_auto]" : "grid-cols-[34px_minmax(0,1fr)_auto]"} items-center gap-2 text-[11px]`}>
      <span className="truncate text-faint" title={label}>{label}</span>
      <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
        {v != null && (
          <motion.div className="h-full rounded-full" style={{ background: tone(v, 0.75, 0.9), originX: 0, width: `${v * 100}%` }}
            initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={spring.soft} />
        )}
      </div>
      <span className="num w-[86px] truncate text-right text-muted">{pctText(v)}{sub ? <span className="text-faint"> {sub}</span> : null}</span>
    </div>
  );
}

function GpuRow({ g }: { g: ResGpu }) {
  return (
    <div className="flex flex-col gap-1">
      <Meter label="GPU" value={g.util} sub={g.temp != null ? `${Math.round(g.temp)}°C` : undefined} />
      {g.mem_total ? <Meter label="显存" value={(g.mem_used ?? 0) / g.mem_total} sub={bytes(g.mem_total, 0)} /> : null}
    </div>
  );
}

function StateDot({ m }: { m: ResMachine }) {
  const color = m.state === "online" ? "bg-green" : m.state === "offline" ? (m.roaming ? "bg-faint" : "bg-red") : "bg-amber";
  return <span className={`h-2 w-2 shrink-0 rounded-full ${color}`} />;
}

export function MachineTile({ m, onOpen, big = false }: { m: ResMachine; onOpen: (name: string) => void; big?: boolean }) {
  const off = m.state !== "online";
  return (
    <button type="button" onClick={() => onOpen(m.name)}
      className={`inner group flex min-w-0 flex-col gap-2 px-3 py-2.5 text-left transition-colors hover:bg-white/[0.04] ${off ? "opacity-60" : ""}`}>
      <div className="flex min-w-0 items-center gap-2">
        <StateDot m={m} />
        <span className={`truncate text-ink ${big ? "text-[15px]" : "text-[13px]"}`}>{m.name}</span>
        <span className="num shrink-0 text-[10px] text-faint">{KIND[m.kind]}{m.os === "windows" ? " · win" : ""}</span>
        <span className="num ml-auto shrink-0 text-[10.5px] text-faint">
          {off ? (m.roaming ? "已关机/离线" : m.state === "offline" ? "离线" : "无数据") : m.uptime ? `运行 ${dur(m.uptime)}` : ""}
        </span>
      </div>
      {!off && (
        <>
          <Meter label="CPU" value={m.cpu} sub={m.cores ? `${m.cores}核` : undefined} />
          <Meter label="内存" value={m.mem_total ? (m.mem_used ?? 0) / m.mem_total : null} sub={m.mem_total ? bytes(m.mem_total, 0) : undefined} />
          {m.disk_total ? <Meter label="磁盘" value={(m.disk_used ?? 0) / m.disk_total} sub={bytes(m.disk_total, 0)} /> : null}
          {m.gpus.map((g, i) => <GpuRow key={i} g={g} />)}
          {big && m.spark.cpu.length > 1 && (
            <div className="grid grid-cols-2 gap-2">
              <div><div className="text-[10px] text-faint">CPU · 24h</div><Spark values={m.spark.cpu} color={C.violet} height={26} max={1} /></div>
              <div><div className="text-[10px] text-faint">内存 · 24h</div><Spark values={m.spark.mem} color={C.blue} height={26} max={1} /></div>
            </div>
          )}
          {m.rx != null && (
            <div className="num flex justify-between text-[10.5px] text-faint">
              <span>↓ {rate(m.rx)}</span><span>↑ {rate(m.tx)}</span>
            </div>
          )}
        </>
      )}
    </button>
  );
}

// ---------------------------------------------------------------- detail sheet

function useHost(name: string | null) {
  const [d, setD] = useState<HostDetail | null | "error">(null);
  useEffect(() => {
    if (!name) return;
    let alive = true;
    setD(null);
    const load = () => fetch(`/api/host/${encodeURIComponent(name)}`).then((r) => r.json())
      .then((j) => alive && setD(j.ok ? j : "error")).catch(() => alive && setD("error"));
    load();
    const t = setInterval(load, 30000);
    return () => { alive = false; clearInterval(t); };
  }, [name]);
  return d;
}

const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <div className="flex flex-col gap-2"><div className="label">{title}</div>{children}</div>
);

function HostBody({ m, d }: { m: ResMachine; d: HostDetail }) {
  const days = ["7 天前", "", "", "", "", "", "现在"];
  return (
    <div className="flex flex-col gap-6">
      {d.week.cpu.length > 1 && (
        <Section title="过去 7 天">
          <Lines series={[{ name: "CPU", values: d.week.cpu.map((v) => (v == null ? null : v * 100)), color: C.violet },
            { name: "内存", values: d.week.mem.map((v) => (v == null ? null : v * 100)), color: C.blue }]}
            max={100} height={140} format={(v) => `${v.toFixed(1)}%`} xLabels={days} />
        </Section>
      )}
      {m.gpus.length > 0 && (
        <Section title="GPU">
          {d.gpus.map((g, i) => (
            <div key={i} className="inner flex flex-col gap-1.5 px-3 py-2">
              <div className="flex justify-between text-[12px]"><span className="text-ink">{g.model}</span>
                <span className="num text-faint">{g.power != null ? `${Math.round(g.power)} W` : ""}{g.temp != null ? ` · ${Math.round(g.temp)}°C` : ""}</span></div>
              <GpuRow g={g} />
            </div>
          ))}
        </Section>
      )}
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <Section title="磁盘">
          {d.disks.length ? d.disks.map((x) => (
            <Meter key={x.mount} label={x.mount} wide value={x.total ? x.used / x.total : null} sub={bytes(x.total, 0)} />
          )) : <span className="text-[12px] text-faint">没有数据</span>}
        </Section>
        <Section title="网卡">
          {d.nics.length ? d.nics.map((n) => (
            <div key={n.name} className="num flex justify-between gap-3 text-[12px]">
              <span className="truncate text-muted">{n.name}</span><span className="shrink-0 text-faint">↓ {rate(n.rx)} · ↑ {rate(n.tx)}</span>
            </div>
          )) : <span className="text-[12px] text-faint">没有流量</span>}
        </Section>
        {d.processes.length > 0 && (
          <Section title="占用最高的进程">
            {d.processes.map((p) => (
              <div key={p.name} className="num grid grid-cols-[minmax(0,1fr)_64px_72px] gap-2 text-[12px]">
                <span className="truncate text-muted">{p.name}</span>
                <span className="text-right text-ink">{(p.cpu * 100).toFixed(1)}%</span>
                <span className="text-right text-faint">{p.rss != null ? bytes(p.rss, 0) : ""}</span>
              </div>
            ))}
          </Section>
        )}
        {d.temps.length > 0 && (
          <Section title="温度">
            {d.temps.map((t) => (
              <div key={t.name} className="num flex justify-between text-[12px]">
                <span className="truncate text-muted">{t.name}</span>
                <span style={{ color: tone(t.c, 70, 85) }}>{t.c}°C</span>
              </div>
            ))}
          </Section>
        )}
        {d.guests.length > 0 && (
          <Section title={`VM 和容器（${d.guests.length}）`}>
            {d.guests.map((g) => (
              <div key={g.name} className="num grid grid-cols-[minmax(0,1fr)_40px_56px_72px] gap-2 text-[12px]">
                <span className="truncate text-muted">{g.name}</span><span className="text-faint">{g.type}</span>
                <span className={g.status === "running" ? "text-green" : "text-faint"}>{g.status === "running" ? "运行" : "停止"}</span>
                <span className="text-right text-faint">{g.maxmem ? bytes(g.mem, 0) : ""}</span>
              </div>
            ))}
          </Section>
        )}
        {d.pods.length > 0 && (
          <Section title="占用最高的 Pod">
            {d.pods.map((p) => (
              <div key={p.namespace + p.pod} className="num flex justify-between gap-3 text-[12px]">
                <span className="truncate text-muted">{p.namespace}/{p.pod}</span><span className="shrink-0 text-faint">{(p.cpu * 100).toFixed(1)}%</span>
              </div>
            ))}
          </Section>
        )}
        {d.ai.length > 0 && (
          <Section title="AI 会话">
            {d.ai.map((s, i) => (
              <div key={s.tool + s.id + i} className="flex justify-between gap-3 text-[12px]">
                <span className="truncate text-muted">{s.project}{s.title ? ` · ${s.title}` : ""}</span>
                <span className={`num shrink-0 ${s.state === "running" ? "text-green" : s.state === "background" ? "text-cyan" : "text-faint"}`}>
                  {s.state === "running" ? "运行中" : s.state === "background" ? "后台" : "空闲"}</span>
              </div>
            ))}
          </Section>
        )}
      </div>
    </div>
  );
}

export function HostSheet({ m, onClose }: { m: ResMachine | null; onClose: () => void }) {
  const d = useHost(m?.name ?? null);
  return (
    <Dialog.Root open={Boolean(m)} onOpenChange={(o) => !o && onClose()}>
      <AnimatePresence>
        {m && (
          <Dialog.Portal forceMount>
            <Dialog.Overlay asChild forceMount>
              <motion.div className="fixed inset-0 z-40 bg-[#05030c]/80" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }} />
            </Dialog.Overlay>
            <div className="safe-pad pointer-events-none fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:[--pad:2rem]">
              <Dialog.Content asChild forceMount aria-describedby={undefined}>
                <motion.div initial={{ opacity: 0, y: 24, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1, transition: spring.snappy }}
                  exit={{ opacity: 0, y: 12, scale: 0.98, transition: { duration: 0.14 } }}
                  drag="y" dragConstraints={{ top: 0, bottom: 0 }} dragElastic={{ top: 0, bottom: 0.6 }}
                  onDragEnd={(_, info) => { if (info.offset.y > 120 || info.velocity.y > 700) onClose(); }}
                  className="card pointer-events-auto flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden bg-[#140f2a]">
                  <div className="flex items-center justify-between px-6 pt-5">
                    <Dialog.Title className="label">{m.name} · {KIND[m.kind]}{m.parent ? ` · 在 ${m.parent} 上` : ""}</Dialog.Title>
                    <Dialog.Close className="flex items-center gap-2 rounded-md p-2 text-muted transition-colors hover:bg-white/5 hover:text-ink">
                      <kbd className="key">esc</kbd><IconClose size={18} />
                    </Dialog.Close>
                  </div>
                  <div tabIndex={0} role="region" aria-label={m.name} className="scroll-thin overflow-y-auto overscroll-contain px-6 pt-3 pb-7">
                    {m.source === "proxmox" ? <p className="text-[12px] text-faint">这台没有装 exporter（设备型系统），数字来自 Proxmox 的虚拟机统计；存储详情见基础设施页的 TrueNAS 卡片。</p>
                      : d === "error" ? <p className="text-[12px] text-red">读取失败</p>
                      : !d ? <div className="h-40 animate-pulse rounded-xl bg-white/[0.03]" />
                      : <HostBody m={m} d={d} />}
                  </div>
                </motion.div>
              </Dialog.Content>
            </div>
          </Dialog.Portal>
        )}
      </AnimatePresence>
    </Dialog.Root>
  );
}
