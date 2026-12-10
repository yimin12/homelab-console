// Proxmox cluster (nodes with 24 h CPU/memory, every VM and container), PBS, and one card that
// answers "how much space is left, everywhere": PVE storages, PBS datastores, the TrueNAS pool and
// the Kubernetes nodes' root disks.
import { topicError } from "../../components/Pending";
import { motion } from "motion/react";
import { Card } from "../../components/Card";
import { Num } from "../../components/Num";
import { spring } from "../../lib/motion";
import type { NasTopic, PveTopic, StorageTopic } from "../../lib/types";
import { ago, bytes, C, dur, Dot, Lines, Problem, Spark, tone, UsageBar } from "./kit";

export function ProxmoxCard({ data }: { data?: PveTopic }) {
  const c = data?.cluster;
  const nodes = c?.nodes ?? [];
  const guests = c?.guests ?? [];
  const running = guests.filter((g) => g.status === "running");
  const detail = (
    <div className="flex flex-col gap-5">
      {nodes.map((n) => (
        <div key={n.name}>
          <div className="label mb-2">{n.name} · 过去 24 小时</div>
          <Lines series={[{ name: "CPU", values: n.history.cpu.map((v) => (v == null ? null : v * 100)), color: C.violet },
            { name: "内存", values: n.history.mem.map((v) => (v == null ? null : v * 100)), color: C.blue }]}
            max={100} height={130} format={(v) => `${v.toFixed(1)}%`} />
        </div>
      ))}
    </div>
  );
  return (
    <Card id="pve" label="proxmox // cluster" className="lg:col-span-7" detail={nodes.length ? detail : undefined} detailTitle="proxmox // 24h"
      aside={nodes.length > 0 && <span className="num text-[11px] text-faint">{running.length}/{guests.length} 运行 · 点开看 24h</span>}>
      {!nodes.length ? <Problem text={c?.error} topic={data} /> : (
        <div className="grid gap-3 sm:grid-cols-2">
          {nodes.map((n, i) => {
            const mem = n.maxmem ? n.mem / n.maxmem : 0;
            const g = guests.filter((x) => x.node === n.name && x.status === "running");
            return (
              <div key={n.name} className="inner flex flex-col gap-2 p-3">
                <div className="flex items-center gap-2">
                  <Dot ok={n.status === "online"} />
                  <span className="num text-[15px] text-ink">{n.name}</span>
                  <span className="num ml-auto text-[11px] text-faint">{n.maxcpu} 核 · 运行 {dur(n.uptime)}</span>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <div><div className="text-[11px] text-faint">CPU</div>
                    <Num value={n.cpu * 100} format={(v) => `${v.toFixed(1)}%`} className="text-[20px] font-semibold" /></div>
                  <div><div className="text-[11px] text-faint">内存</div>
                    <span style={{ color: tone(mem, 0.8, 0.92) }}><Num value={mem * 100} format={(v) => `${v.toFixed(1)}%`} className="text-[20px] font-semibold" /></span></div>
                  <div><div className="text-[11px] text-faint">运行中</div>
                    <span className="num text-[20px] font-semibold">{g.filter((x) => x.type === "VM").length}<span className="text-[12px] text-faint"> VM </span>
                      {g.filter((x) => x.type === "LXC").length}<span className="text-[12px] text-faint"> CT</span></span></div>
                </div>
                <div>
                  <div className="flex justify-between text-[10px] text-faint"><span>CPU 24h</span><span className="num">{bytes(n.mem)} / {bytes(n.maxmem)}</span></div>
                  <Spark values={n.history.cpu} color={C.violet} max={Math.max(0.05, ...n.history.cpu.filter((v): v is number => v != null))} />
                  <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
                    <motion.div className="h-full rounded-full" style={{ originX: 0, background: tone(mem, 0.8, 0.92) }}
                      initial={{ scaleX: 0 }} animate={{ scaleX: mem }} transition={{ ...spring.soft, delay: 0.2 + i * 0.1 }} />
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

export function GuestsCard({ data }: { data?: PveTopic }) {
  const guests = data?.cluster?.guests ?? [];
  return (
    <Card id="guests" label="proxmox // vm · lxc" className="flex-1"
      aside={guests.length > 0 && <span className="num text-[11px] text-faint">{guests.length} 台</span>}>
      {!guests.length ? <Problem text={data?.cluster?.error} topic={data} /> : (
        <div tabIndex={0} role="region" aria-label="虚拟机和容器表格" className="scroll-thin -mx-1 max-h-64 overflow-auto px-1">
          <div className="grid min-w-[620px] grid-cols-[18px_minmax(0,1.3fr)_56px_56px_70px_minmax(0,1.2fr)_minmax(0,1fr)_72px] items-center gap-x-3 gap-y-1.5 text-[12px]">
            {["", "名称", "类型", "节点", "CPU", "内存", "磁盘", "运行"].map((h) => <span key={h} className="text-[11px] text-faint">{h}</span>)}
            {guests.map((g, i) => {
              const on = g.status === "running", mem = g.maxmem ? g.mem / g.maxmem : 0, disk = g.maxdisk ? g.disk / g.maxdisk : 0;
              return [
                <Dot key={`d${i}`} ok={on ? true : null} />,
                <span key={`n${i}`} className={`truncate ${on ? "text-ink" : "text-faint"}`}><span className="num text-faint">{g.vmid} </span>{g.name}</span>,
                <span key={`t${i}`} className="num text-muted">{g.type}</span>,
                <span key={`o${i}`} className="num text-muted">{g.node}</span>,
                <span key={`c${i}`} className="num">{on ? `${(g.cpu * 100).toFixed(1)}%` : "—"}</span>,
                <MiniBar key={`m${i}`} f={mem} text={on ? `${bytes(g.mem)} / ${bytes(g.maxmem)}` : bytes(g.maxmem)} on={on} />,
                <MiniBar key={`k${i}`} f={disk} text={g.disk ? `${bytes(g.disk)} / ${bytes(g.maxdisk)}` : bytes(g.maxdisk)} on={on && !!g.disk} />,
                <span key={`u${i}`} className="num text-faint">{on ? dur(g.uptime) : "已停止"}</span>,
              ];
            })}
          </div>
        </div>
      )}
    </Card>
  );
}

function MiniBar({ f, text, on }: { f: number; text: string; on: boolean }) {
  return (
    <div className="min-w-0">
      <div className="num truncate text-[11px] text-muted">{text}</div>
      <div className="h-1 overflow-hidden rounded-full bg-white/[0.06]">
        {on && <motion.div className="h-full rounded-full" style={{ originX: 0, background: tone(f, 0.8, 0.92) }}
          initial={{ scaleX: 0 }} animate={{ scaleX: f }} transition={spring.soft} />}
      </div>
    </div>
  );
}

export function PbsCard({ data }: { data?: PveTopic }) {
  const p = data?.pbs;
  return (
    <Card id="pbs" label="pbs // backups" className="lg:col-span-4"
      aside={p?.groups?.[0] && <span className="num text-[11px] text-faint">最近 {ago(p.groups[0].last)}</span>}>
      {!p?.stores ? <Problem text={p?.error} topic={data} /> : (
        <>
          {p.stores.map((s) => <UsageBar key={s.name} name={s.name} sub={s.full_at ? `预计 ${new Date(s.full_at * 1000).toLocaleDateString("zh-CN")} 满` : undefined}
            used={s.used} total={s.total} color={C.orange} />)}
          <div className="label mt-1">备份组</div>
          <div className="flex flex-col gap-1">
            {(p.groups ?? []).slice(0, 6).map((g) => (
              <div key={g.id} className="flex items-baseline gap-2 border-t border-dashed border-line pt-1 text-[12px]">
                <span className="num text-ink">{g.id}</span><span className="truncate text-faint">{g.comment}</span>
                <span className="num ml-auto shrink-0 text-[11px] text-muted">{g.count} 份 · {ago(g.last)}</span>
              </div>
            ))}
          </div>
          <div className="label mt-1">最近任务</div>
          <div className="flex flex-col gap-1">
            {(p.tasks ?? []).slice(0, 5).map((t, i) => {
              const ok = t.status === "OK", warn = t.status.startsWith("WARNINGS");
              return (
                <div key={i} className="flex items-baseline gap-2 text-[12px]">
                  <Dot ok={ok || warn ? true : t.status === "running" ? null : false} warn={warn} />
                  <span className="num text-muted">{t.type}</span><span className="truncate text-faint">{t.id}</span>
                  <span className="num ml-auto shrink-0 text-[11px] text-faint">{ago(t.start)}</span>
                </div>
              );
            })}
          </div>
        </>
      )}
    </Card>
  );
}

// Every place data lives, and how much room is left in it.
export function SpaceCard({ pve, nas, storage }: { pve?: PveTopic; nas?: NasTopic; storage?: StorageTopic }) {
  const pveStores = pve?.cluster?.storages ?? [];
  const groups: { title: string; rows: { name: string; sub?: string; used: number; total: number; color: string }[] }[] = [
    { title: "TrueNAS", rows: nas?.pool ? [{ name: nas.pool.name, sub: `${nas.pool.layout} · ${nas.pool.status}`, used: nas.pool.used, total: nas.pool.used + nas.pool.free, color: C.cyan }] : [] },
    { title: "Proxmox 根分区", rows: (pve?.cluster?.nodes ?? []).map((n) => ({ name: n.name, sub: "root", used: n.disk, total: n.maxdisk, color: C.purple })) },
    { title: "Proxmox 存储", rows: pveStores.map((s) => ({ name: s.name, sub: `${s.type ?? ""} · ${s.shared ? "共享" : s.nodes.join(",")}`, used: s.used, total: s.total, color: C.violet })) },
    { title: "PBS", rows: (pve?.pbs?.stores ?? []).map((s) => ({ name: s.name, sub: "datastore", used: s.used, total: s.total, color: C.orange })) },
    { title: "k8s 节点磁盘", rows: (storage?.nodes ?? []).map((n) => ({ name: n.name, sub: "/", used: n.used, total: n.total, color: C.blue })) },
  ];
  const all = groups.flatMap((g) => g.rows);
  const free = all.reduce((s, r) => s + Math.max(0, r.total - r.used), 0);
  return (
    <Card id="space" label="disk // 剩余空间" className="lg:col-span-5"
      aside={all.length > 0 && <span className="text-[11px] text-faint">共剩 <span className="num text-[14px] text-green">{bytes(free)}</span></span>}>
      {!all.length ? <Problem topic={[pve, nas, storage].find((t) => topicError(t)) ?? pve ?? nas ?? storage} /> : groups.filter((g) => g.rows.length).map((g, gi) => (
        <div key={g.title} className="flex flex-col gap-0.5">
          <div className="label mb-0.5">{g.title}</div>
          {g.rows.map((r, i) => <UsageBar key={r.name + i} {...r} compact delay={0.1 + gi * 0.08 + i * 0.04} />)}
        </div>
      ))}
    </Card>
  );
}
