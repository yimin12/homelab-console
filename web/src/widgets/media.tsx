// The old board's bottom row, native: Jellyfin now playing, Immich library and Paperless inbox
// (data from topic "appinfo"), and the "集群挂了怎么办" note with the direct IPv4 links.
import { motion } from "motion/react";
import { Card } from "../components/Card";
import { Num } from "../components/Num";
import { Pending } from "../components/Pending";
import { spring } from "../lib/motion";
import { useTopic } from "../lib/stream";
import type { AppInfo, AppInfoTopic } from "../lib/types";

const metric = (info: AppInfo | undefined, label: string) => info?.metrics?.find((m) => m.label === label)?.value;
const num = (v: unknown) => (typeof v === "number" ? v : 0);

function Row({ icon, label, value, delay }: { icon: string; label: string; value: number | string; delay: number }) {
  return (
    <motion.div className="inner flex items-center gap-3 px-3 py-2.5" initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }}
      transition={{ ...spring.soft, delay }}>
      <span className="w-5 text-center text-[15px] text-violet">{icon}</span>
      <span className="text-[13px] text-muted">{label}</span>
      <span className="num ml-auto text-[15px] text-ink">{typeof value === "number" ? <Num value={value} /> : value}</span>
    </motion.div>
  );
}

function Jellyfin({ info }: { info: AppInfo }) {
  const items = info?.items ?? [];
  const playing = num(metric(info, "正在播放"));
  return (
    <>
      <div className="grid grid-cols-[1fr_auto] gap-2 border-b border-line pb-1 text-[11px] text-faint"><span>正在播放</span><span>进度</span></div>
      <div className="flex min-h-[120px] flex-1 flex-col gap-1.5">
        {items.length ? items.map((it, i) => (
          <motion.div key={it.title + i} className="inner flex items-center gap-3 px-3 py-2" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
            transition={{ ...spring.soft, delay: i * 0.05 }}>
            <div className="min-w-0 flex-1"><div className="truncate text-[13px]">{it.title}</div><div className="truncate text-[11px] text-faint">{it.sub}</div></div>
            <span className="num text-[12px] text-green">{it.right}</span>
          </motion.div>
        )) : <div className="flex flex-1 items-center justify-center text-[12px] text-faint">没有正在播放的内容</div>}
      </div>
      <div className="flex items-center gap-4 text-[12px] text-muted">
        <span>▶ <Num value={playing} /> 个播放中</span>
        <span>电影 <Num value={num(metric(info, "电影"))} /></span>
        <span>剧集 <Num value={num(metric(info, "剧集"))} /></span>
        <span>单集 <Num value={info?.extra?.episodes ?? 0} /></span>
      </div>
    </>
  );
}

function Immich({ info }: { info: AppInfo }) {
  return (
    <>
      <div className="flex flex-1 flex-col gap-2">
        <Row icon="◎" label="用户" value={info?.extra?.users ?? 0} delay={0.05} />
        <Row icon="▣" label="照片" value={num(metric(info, "照片"))} delay={0.1} />
        <Row icon="▶" label="视频" value={num(metric(info, "视频"))} delay={0.15} />
        <Row icon="◫" label="已用空间" value={String(metric(info, "占用") ?? "—")} delay={0.2} />
      </div>
    </>
  );
}

function Paperless({ info }: { info: AppInfo }) {
  const inbox = num(metric(info, "收件箱")), total = num(metric(info, "文档"));
  const ratio = total ? inbox / total : 0;
  return (
    <>
      <div className="flex items-center gap-4">
        <div className="flex-1">
          <div className="text-[11px] text-faint">收件箱比例</div>
          <div className="num text-[15px]"><span className="text-orange">{inbox} 待处理</span><span className="text-faint"> / 共 {total}</span></div>
        </div>
        <div className="relative h-20 w-20">
          <svg viewBox="0 0 44 44" className="h-full w-full -rotate-90">
            <circle cx="22" cy="22" r="18" fill="none" stroke="rgb(255 255 255 / .08)" strokeWidth="4" />
            <motion.circle cx="22" cy="22" r="18" fill="none" stroke="var(--color-orange)" strokeWidth="4" strokeLinecap="round"
              initial={{ pathLength: 0 }} animate={{ pathLength: Math.max(0.001, ratio) }} transition={{ ...spring.soft, delay: 0.2 }} />
          </svg>
          <span className="num absolute inset-0 flex items-center justify-center text-[14px]">{Math.round(ratio * 100)}%</span>
        </div>
      </div>
      <div className="grid flex-1 grid-cols-3 gap-2">
        {[["◎", "联系人", info?.extra?.correspondents ?? 0], ["#", "标签", num(metric(info, "标签"))], ["▤", "文档类型", info?.extra?.document_types ?? 0]].map(([i, l, v], k) => (
          <motion.div key={l as string} className="inner flex flex-col items-center justify-center gap-1 py-3" initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }}
            transition={{ ...spring.bouncy, delay: 0.1 + k * 0.05 }}>
            <span className="text-[15px] text-muted">{i}</span>
            <Num value={v as number} className="glow text-[22px] font-semibold text-violet" />
            <span className="text-[11px] text-faint">{l}</span>
          </motion.div>
        ))}
      </div>
    </>
  );
}

// Kept in the page (not fetched) so the note shows as long as the page itself loads.
const LINKS: [string, string][] = [
  ["pve01", "https://192.168.10.20:8006"], ["pve02", "https://192.168.10.21:8006"], ["TrueNAS 192.168.10.58", "https://192.168.10.58"],
  ["AdGuard A", "http://192.168.10.53"], ["AdGuard B", "http://192.168.10.54"], ["Uptime Kuma 192.168.10.56", "http://192.168.10.56:3001"],
  ["Glances 192.168.10.57", "http://192.168.10.57:61208/browser"], ["路由器 192.168.10.1", "https://192.168.10.1"],
];

function RescueCard() {
  return (
    <Card id="rescue" label="rescue // 集群挂了怎么办" className="lg:col-span-12">
      <p className="text-[13px] leading-relaxed text-muted">
        <span className="text-ink">这张卡片也在集群里，集群挂了就看不到，请提前存好书签：</span>应急页{" "}
        <a className="break-all text-blue hover:underline" href="http://192.168.10.56:3001/status/homelab" target="_blank" rel="noopener">http://192.168.10.56:3001/status/homelab</a>
        ；pve01 也挂了时用 pve02 <a className="break-all text-blue hover:underline" href="https://192.168.10.21:8006" target="_blank" rel="noopener">https://192.168.10.21:8006</a>。
      </p>
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        <span className="text-ink">用 IPv4 直连（PVE 和 TrueNAS 有证书警告，属正常）：</span>
        {LINKS.map(([name, href]) => (
          <a key={href} href={href} target="_blank" rel="noopener" className="rounded-md border border-line bg-white/[0.03] px-2 py-0.5 max-md:py-2.5 text-blue transition hover:border-violet/60 hover:bg-violet/10">{name}</a>
        ))}
      </div>
      <p className="text-[12px] text-faint">
        <span className="text-muted">没有 IP 入口，要先修集群：</span>Vault、Vaultwarden、Authentik、Homarr、Kiali。不在家时先连 Tailscale；Tailscale 也不通就用 WiFiman。
      </p>
    </Card>
  );
}

const MEDIA = [
  { id: "jellyfin", label: "now playing", Content: Jellyfin, minHeight: "min-h-[230px] lg:min-h-[248px]" },
  { id: "immich", label: "library", Content: Immich, minHeight: "min-h-[248px]" },
  { id: "paperless", label: "inbox", Content: Paperless, minHeight: "min-h-[244px] lg:min-h-[248px]" },
];

export function MediaRow() {
  const topic = useTopic<AppInfoTopic>("appinfo");
  return (
    <>
      {MEDIA.map(({ id, label, Content, minHeight }) => {
        const info = topic?.apps?.[id];
        return (
          <Card key={id} id={`m-${id}`} label={`${id} // ${label}`} className={`lg:col-span-4 ${minHeight}`}>
            {info?.metrics?.length && !info.error ? <Content info={info} /> : <Pending topic={info ?? topic} className="flex-1" />}
          </Card>
        );
      })}
      <RescueCard />
    </>
  );
}
