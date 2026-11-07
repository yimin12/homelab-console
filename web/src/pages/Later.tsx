// Pages built in later phases. Until then they point to the same view on the old Homarr board.
import { motion } from "motion/react";
import { Card } from "../components/Card";
import { stagger } from "../lib/motion";
import type { Page } from "../lib/router";

const PLAN: Record<string, { old: string; items: string[] }> = {
  infra: {
    old: "https://home.dev.example.com/boards/infra",
    items: ["Proxmox 集群", "TrueNAS 存储、热力图和实时 I/O", "AdGuard DNS", "3D 地球", "Uptime Kuma", "集群负载", "版本雷达"],
  },
  ai: {
    old: "https://home.dev.example.com/boards/ai",
    items: ["AI 用量和花费", "CI/CD", "GitHub 新星"],
  },
};

export default function Later({ page }: { page: Page }) {
  const plan = PLAN[page.id];
  return (
    <motion.div variants={stagger} initial="hidden" animate="show" className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      <Card id={`later-${page.id}`} label={`${page.short} // next phase`} className="lg:col-span-7">
        <h1 className="text-[28px] font-semibold">{page.label}</h1>
        <p className="text-[14px] text-muted">这一页在下一阶段原生重做，现在先看旧看板的同一页。</p>
        <ul className="mt-2 grid grid-cols-2 gap-2">
          {plan.items.map((x) => <li key={x} className="inner px-3 py-2 text-[13px] text-muted">{x}</li>)}
        </ul>
        <a href={plan.old} className="mt-3 inline-flex w-fit items-center rounded-full bg-ink px-4 py-2 text-[13px] font-medium text-bg transition hover:scale-[1.03]">
          打开旧看板
        </a>
      </Card>
    </motion.div>
  );
}
