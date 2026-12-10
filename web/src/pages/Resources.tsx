// 资源: every machine in one place (homelab develop.md 18). One card per physical host; its VMs and
// LXCs sit inside it as tiles. Click any machine for its seven-day curves, disks, NICs, temperatures,
// top processes and what runs on it. Topic "resources" (backend/resources.py); the 电量 card under the
// summary is topic "power" (backend/power.py).
import { useState } from "react";
import { Card } from "../components/Card";
import { Num } from "../components/Num";
import { useTopic } from "../lib/stream";
import type { PowerTopic, ResMachine, ResourcesTopic } from "../lib/types";
import { bytes } from "../widgets/infra/kit";
import { PowerCard } from "../widgets/power";
import { HostSheet, MachineTile } from "../widgets/resources";

function Summary({ d }: { d: ResourcesTopic }) {
  const s = d.summary;
  const items: [string, number, (v: number) => string][] = [
    ["在线机器", s.online, (v) => `${Math.round(v)} / ${s.total}`],
    ["物理 CPU 核", s.cores, (v) => String(Math.round(v))],
    ["物理内存已用", s.mem_used, (v) => `${bytes(v, 0)} / ${bytes(s.mem_total, 0)}`],
    ["在线 GPU", s.gpus, (v) => String(Math.round(v))],
  ];
  return (
    <div className="grid grid-cols-2 gap-3 lg:col-span-12 lg:grid-cols-4">
      {items.map(([label, v, f]) => (
        <div key={label} className="card flex min-w-0 flex-col gap-1 px-4 py-3">
          <div className="glow truncate text-[20px] font-semibold text-violet"><Num value={v} format={f} /></div>
          <div className="truncate text-[11px] text-faint">{label}{label === "在线机器" && d.stale ? " · 数据过期" : ""}</div>
        </div>
      ))}
    </div>
  );
}

function HostGroup({ host, children, onOpen }: { host: ResMachine; children: ResMachine[]; onOpen: (n: string) => void }) {
  const wide = children.length >= 4;
  return (
    <Card id={`res-${host.name}`} label={`${host.name} // ${children.length ? `${children.length} 台 VM/LXC` : "host"}`}
      className={wide ? "lg:col-span-12" : children.length ? "lg:col-span-6" : "lg:col-span-4"}>
      <div className={`grid gap-3 ${wide ? "grid-cols-1 md:grid-cols-[minmax(0,1.2fr)_minmax(0,3fr)]" : children.length ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-1"}`}>
        <MachineTile m={host} onOpen={onOpen} big />
        {children.length > 0 && (
          <div className={`grid content-start gap-2 ${wide ? "grid-cols-1 sm:grid-cols-2 xl:grid-cols-3" : "grid-cols-1"}`}>
            {children.map((c) => <MachineTile key={c.name} m={c} onOpen={onOpen} />)}
          </div>
        )}
      </div>
    </Card>
  );
}

export default function Resources({ tab }: { tab: string }) {
  const d = useTopic<ResourcesTopic>("resources");
  const power = useTopic<PowerTopic>("power");
  const [open, setOpen] = useState<string | null>(null);
  const unavailable = !d ? <div className="card h-36 animate-pulse lg:col-span-12" /> :
    <div className="card mt-2 flex min-h-[140px] items-center justify-center p-5 lg:col-span-12">
      <span className="num text-[12px] text-faint">$ 资源数据暂时不可用</span>
    </div>;
  if (!d?.ok || !d.machines) return (
    <div className="rise grid gap-4 lg:grid-cols-12">
      {unavailable}
      {tab === "overview" && <PowerCard d={power} />}
    </div>
  );
  const hosts = d.machines.filter((m) => m.kind === "physical");
  const kids = (h: string) => d.machines.filter((m) => m.parent === h);
  // Hosts with the most guests first (pve01, pve02), then the rest in inventory order.
  const ordered = [...hosts].sort((a, b) => kids(b.name).length - kids(a.name).length);
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {tab === "overview" ? <>
        <Summary d={d} />
        <PowerCard d={power} />
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:col-span-12 xl:grid-cols-4">
          {ordered.map((host) => <MachineTile key={host.name} m={host} onOpen={setOpen} />)}
        </div>
      </> : ordered.map((h) => <HostGroup key={h.name} host={h} children={kids(h.name)} onOpen={setOpen} />)}
      <HostSheet m={d.machines.find((m) => m.name === open) ?? null} onClose={() => setOpen(null)} />
    </div>
  );
}
