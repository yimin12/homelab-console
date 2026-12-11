// 基础设施: PBS and the space left everywhere (the Proxmox nodes moved to the 资源 page), TrueNAS (heatmaps, treemap, I/O), VMs and containers, PBS, Kubernetes nodes, pods and
// volumes, then disks, DNS, uptime probes and the version radar. Topics: pve, nas, storage, health
// (backend/infra.py), cluster and radar (backend/sources.py). 巡检: the homelab doctor (backend app.py /api/doctor,
// admins only).
import { Boundary } from "../components/Boundary";
import { useTopic } from "../lib/stream";
import type { ClusterTopic, HealthTopic, NasTopic, PveTopic, RadarTopic, StorageTopic } from "../lib/types";
import { GuestsCard, PbsCard, SpaceCard } from "../widgets/infra/proxmox";
import { NasCard } from "../widgets/infra/nas";
import { NodesCard, PodsCard, PvcCard } from "../widgets/infra/k8s";
import { DisksCard, DnsCard, KumaCard, RadarCard } from "../widgets/infra/health";
import { DoctorPanel } from "../widgets/infra/doctor";

const col = "flex min-w-0 flex-col gap-4 [&>*:last-child]:flex-1";

export default function Infra({ tab }: { tab: string }) {
  const pve = useTopic<PveTopic>("pve");
  const nas = useTopic<NasTopic>("nas");
  const storage = useTopic<StorageTopic>("storage");
  const health = useTopic<HealthTopic>("health");
  const cluster = useTopic<ClusterTopic>("cluster");
  const radar = useTopic<RadarTopic>("radar");
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {tab === "proxmox" && <>
        <div className={`${col} lg:col-span-6`}><Boundary label="PbsCard" className="card mt-2"><PbsCard data={pve} /></Boundary></div>
        <div className={`${col} lg:col-span-6`}><Boundary label="SpaceCard" className="card mt-2"><SpaceCard pve={pve} nas={nas} storage={storage} /></Boundary></div>
        <div className={`${col} lg:col-span-12`}><Boundary label="GuestsCard" className="card mt-2"><GuestsCard data={pve} /></Boundary></div>
      </>}
      {tab === "kubernetes" && <>
        <div className={`${col} lg:col-span-7`}><Boundary label="NodesCard" className="card mt-2"><NodesCard data={cluster} /></Boundary></div>
        <div className={`${col} lg:col-span-5`}><Boundary label="PodsCard" className="card mt-2"><PodsCard data={cluster} /></Boundary></div>
        <div className={`${col} lg:col-span-12`}><Boundary label="PvcCard" className="card mt-2"><PvcCard data={storage} /></Boundary></div>
      </>}
      {tab === "storage" && <>
        <div className={`${col} lg:col-span-7`}><Boundary label="NasCard" className="card mt-2"><NasCard data={nas} /></Boundary></div>
        <div className={`${col} lg:col-span-5`}><Boundary label="DisksCard" className="card mt-2"><DisksCard data={health} /></Boundary></div>
      </>}
      {tab === "health" && <>
        <div className={`${col} lg:col-span-4`}><Boundary label="DnsCard" className="card mt-2"><DnsCard data={health} /></Boundary></div>
        <div className={`${col} lg:col-span-4`}><Boundary label="KumaCard" className="card mt-2"><KumaCard data={health} /></Boundary></div>
        <div className={`${col} lg:col-span-4`}><Boundary label="RadarCard" className="card mt-2"><RadarCard data={radar} /></Boundary></div>
      </>}
      {tab === "doctor" && <div className="min-w-0 lg:col-span-12"><Boundary label="DoctorPanel" className="card mt-2"><DoctorPanel col={col} /></Boundary></div>}
    </div>
  );
}
