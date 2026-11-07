// 基础设施: everything the old board's infrastructure page showed, native. Proxmox and the space left
// everywhere, TrueNAS (heatmaps, treemap, I/O), VMs and containers, PBS, Kubernetes nodes, pods and
// volumes, then disks, DNS, uptime probes and the version radar. Topics: pve, nas, storage, health
// (backend/infra.py), cluster and radar (backend/sources.py).
import { motion } from "motion/react";
import { stagger } from "../lib/motion";
import { useTopic } from "../lib/stream";
import type { ClusterTopic, HealthTopic, NasTopic, PveTopic, RadarTopic, StorageTopic } from "../lib/types";
import { GuestsCard, PbsCard, ProxmoxCard, SpaceCard } from "../widgets/infra/proxmox";
import { NasCard } from "../widgets/infra/nas";
import { NodesCard, PodsCard, PvcCard } from "../widgets/infra/k8s";
import { DisksCard, DnsCard, KumaCard, RadarCard } from "../widgets/infra/health";

const col = "flex min-w-0 flex-col gap-4 [&>*:last-child]:flex-1";

export default function Infra() {
  const pve = useTopic<PveTopic>("pve");
  const nas = useTopic<NasTopic>("nas");
  const storage = useTopic<StorageTopic>("storage");
  const health = useTopic<HealthTopic>("health");
  const cluster = useTopic<ClusterTopic>("cluster");
  const radar = useTopic<RadarTopic>("radar");
  return (
    // Same arrangement as the old board's infra page: Proxmox | TrueNAS on top, then DNS, space and
    // uptime, then cluster load and the version radar; the detail cards follow. Each card sits in a
    // wrapper that sets its width and lets it fill the row's height.
    <motion.div variants={stagger} initial="hidden" animate="show" className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      <div className={`${col} lg:col-span-5`}><ProxmoxCard data={pve} /><PbsCard data={pve} /></div>
      <div className={`${col} lg:col-span-7`}><NasCard data={nas} /></div>
      <div className={`${col} lg:col-span-4`}><DnsCard data={health} /></div>
      <div className={`${col} lg:col-span-4`}><SpaceCard pve={pve} nas={nas} storage={storage} /></div>
      <div className={`${col} lg:col-span-4`}><KumaCard data={health} /></div>
      <div className={`${col} lg:col-span-8`}><NodesCard data={cluster} /></div>
      <div className={`${col} lg:col-span-4`}><RadarCard data={radar} /></div>
      <div className={`${col} lg:col-span-7`}><GuestsCard data={pve} /></div>
      <div className={`${col} lg:col-span-5`}><PodsCard data={cluster} /></div>
      <div className={`${col} lg:col-span-12`}><DisksCard data={health} /></div>
      <div className={`${col} lg:col-span-12`}><PvcCard data={storage} /></div>
    </motion.div>
  );
}
