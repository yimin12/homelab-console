// Kubernetes: node CPU over 24 h, memory now, the pods using the most memory, and every PVC with its
// size, where it lives and (when the volume has its own filesystem) how much is used.
import { motion } from "motion/react";
import { Card } from "../../components/Card";
import { spring } from "../../lib/motion";
import type { ClusterTopic, StorageTopic } from "../../lib/types";
import { bytes, Legend, Lines, PALETTE, Problem, tone } from "./kit";

export function NodesCard({ data }: { data?: ClusterTopic }) {
  const nodes = data?.nodes ?? [];
  const labels = Array.from({ length: 48 }, (_, i) => {
    const d = new Date(Date.now() - (47 - i) * 1800e3);
    return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  });
  return (
    <Card id="k8s-nodes" label="k8s // nodes" className="lg:col-span-4"
      aside={<Legend items={nodes.map((n, i) => ({ name: n.name, color: PALETTE[i % PALETTE.length] }))} />}>
      {!nodes.length ? <Problem text={data?.error} topic={data} /> : (
        <>
          <div className="label">CPU · 过去 24 小时（每 30 分钟）</div>
          <Lines series={nodes.map((n, i) => ({ name: n.name, values: n.history.map((v) => v * 100), color: PALETTE[i % PALETTE.length] }))}
            height={120} format={(v) => `${v.toFixed(1)}%`} fill={false} xLabels={labels.slice(-Math.max(...nodes.map((n) => n.history.length)))} />
          <div className="grid gap-2 sm:grid-cols-3">
            {nodes.map((n, i) => (
              <div key={n.name} className="inner px-3 py-2">
                <div className="flex items-center gap-2 text-[12px]"><span className="h-1.5 w-3 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} />
                  <span className="num truncate text-ink">{n.name}</span></div>
                <div className="num mt-1 flex justify-between text-[11px] text-muted"><span>CPU {(n.cpu * 100).toFixed(1)}%</span><span>内存 {(n.mem * 100).toFixed(0)}%</span></div>
                <div className="mt-1 h-1 overflow-hidden rounded-full bg-white/[0.06]">
                  <motion.div className="h-full rounded-full" style={{ originX: 0, background: tone(n.mem, 0.8, 0.92) }}
                    initial={{ scaleX: 0 }} animate={{ scaleX: n.mem }} transition={{ ...spring.soft, delay: 0.2 + i * 0.08 }} />
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </Card>
  );
}

export function PodsCard({ data }: { data?: ClusterTopic }) {
  const pods = (data?.pods ?? []).slice(0, 10);
  const max = Math.max(1, ...pods.map((p) => p.mem));
  return (
    <Card id="k8s-pods" label="k8s // top pods" className="lg:col-span-4" aside={<span className="text-[11px] text-faint">按内存</span>}>
      {!pods.length ? <Problem text={data?.error} topic={data} /> : (
        <div tabIndex={0} role="region" aria-label="Pod 内存排行" className="scroll-thin flex max-h-64 flex-col gap-1.5 overflow-y-auto">
          {pods.map((p, i) => (
            <div key={p.ns + p.pod} className="grid grid-cols-[minmax(0,1fr)_70px_64px] items-center gap-3 text-[12px]">
              <div className="min-w-0">
                <div className="truncate"><span className="text-faint">{p.ns}/</span><span className="text-ink">{p.pod}</span></div>
                <div className="h-1 overflow-hidden rounded-full bg-white/[0.05]">
                  <motion.div className="h-full rounded-full" style={{ originX: 0, background: PALETTE[i % PALETTE.length] }}
                    initial={{ scaleX: 0 }} animate={{ scaleX: p.mem / max }} transition={{ ...spring.soft, delay: 0.1 + i * 0.04 }} />
                </div>
              </div>
              <span className="num text-right text-muted">{bytes(p.mem)}</span>
              <span className="num text-right text-faint">{(p.cpu * 1000).toFixed(0)}m</span>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

export function PvcCard({ data }: { data?: StorageTopic }) {
  const pvcs = data?.pvcs ?? [];
  const free = Object.fromEntries((data?.nodes ?? []).map((n) => [n.name, n.free]));
  const total = pvcs.reduce((s, p) => s + p.total, 0);
  return (
    <Card id="pvc" label="k8s // volumes" className="lg:col-span-12"
      aside={pvcs.length > 0 && <span className="num text-[11px] text-faint">{pvcs.length} 个 PVC · 申请共 {bytes(total)}</span>}>
      {!pvcs.length ? <Problem text={data?.error} topic={data} /> : (
        <>
          <div tabIndex={0} role="region" aria-label="PVC 明细" className="scroll-thin grid max-h-56 grid-cols-1 gap-x-6 gap-y-2 overflow-y-auto md:grid-cols-2 2xl:grid-cols-3">
            {pvcs.map((p, i) => {
              const nfs = !p.class;
              const where = nfs ? "NFS · TrueNAS" : p.node ? `${p.class} · ${p.node}` : `${p.class} · 未挂载`;
              const f = p.used != null && p.total ? p.used / p.total : null;
              return (
                <div key={p.ns + p.name} className="min-w-0 border-t border-dashed border-line pt-1.5">
                  <div className="flex items-baseline gap-2 text-[12px]">
                    <span className="truncate"><span className="text-faint">{p.ns}/</span><span className="text-ink">{p.name}</span></span>
                    <span className="num ml-auto shrink-0 text-muted">{bytes(p.total)}</span>
                  </div>
                  <div className="mt-1 flex items-center gap-2">
                    <div className="h-1 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
                      {f != null && <motion.div className="h-full rounded-full" style={{ originX: 0, background: tone(f, 0.8, 0.9) }}
                        initial={{ scaleX: 0 }} animate={{ scaleX: f }} transition={{ ...spring.soft, delay: 0.1 + i * 0.02 }} />}
                    </div>
                    <span className="num shrink-0 text-[10px] text-faint">
                      {f != null ? `已用 ${bytes(p.used)} · 还剩 ${bytes(p.free)}`
                        : nfs ? `${where} · 见数据集` : p.node ? `${where} · 节点剩 ${bytes(free[p.node])}` : where}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
          <div className="text-[11px] text-faint">local-path 卷是节点上的目录，没有单独的用量，受所在节点磁盘剩余空间限制；NFS 卷的用量见 TrueNAS 数据集。</div>
        </>
      )}
    </Card>
  );
}

