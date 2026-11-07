// CI/CD (topic "cicd"): star-monitor's Forgejo Actions pipeline as a stage strip (test → image →
// scan → deploy), recent runs, and what Argo CD runs in the cluster.
import { motion } from "motion/react";
import { Card } from "../../components/Card";
import { spring } from "../../lib/motion";
import type { CicdTopic } from "../../lib/types";
import { ago, dur } from "./format";

function tone(status: string, conclusion: string | null) {
  if (status !== "completed") return { c: "var(--color-blue)", t: "运行中", cls: "text-blue" };
  if (conclusion === "success") return { c: "var(--color-green)", t: "成功", cls: "text-green" };
  if (conclusion === "skipped" || conclusion === "cancelled") return { c: "var(--color-faint)", t: conclusion === "skipped" ? "跳过" : "取消", cls: "text-faint" };
  return { c: "var(--color-red)", t: "失败", cls: "text-red" };
}

export function CicdCard({ d }: { d: CicdTopic }) {
  const last = d.runs[0];
  const app = d.apps[0];
  return (
    <Card id="ci-cd" label={`ci/cd // ${d.repo.split("/")[1] ?? d.repo}`} className="lg:col-span-7"
      aside={last && <a href={last.url} target="_blank" rel="noopener" onClick={(e) => e.stopPropagation()} className="text-[11px] text-faint hover:text-ink">Forgejo Actions ↗</a>}>
      <div className="label">最近一次流水线{last ? ` · ${last.sha} · ${ago(last.updated)}` : ""}</div>
      <div className="flex items-stretch gap-2">
        {d.jobs.map((j, i) => {
          const t = tone(j.status, j.conclusion);
          return (
            <div key={j.name} className="flex flex-1 items-center gap-2">
              <motion.div className="inner relative flex flex-1 flex-col items-center gap-1 overflow-hidden py-3"
                initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ ...spring.soft, delay: 0.1 + i * 0.09 }}>
                <motion.span className="absolute inset-x-0 bottom-0 h-[3px]" style={{ background: t.c, originX: 0 }}
                  initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: 0.5, delay: 0.25 + i * 0.12 }} />
                <span className="text-[13px] text-ink">{j.name}</span>
                <span className={`text-[11px] ${t.cls}`}>{t.t}</span>
                <span className="num text-[10px] text-faint">{dur(j.started, j.completed)}</span>
              </motion.div>
              {i < d.jobs.length - 1 && <span className="text-faint">→</span>}
            </div>
          );
        })}
      </div>
      <div className="label mt-1">最近的提交</div>
      <div className="flex flex-col">
        {d.runs.map((r, i) => {
          const t = tone(r.status, r.conclusion);
          return (
            <motion.a key={r.id} href={r.url} target="_blank" rel="noopener" onClick={(e) => e.stopPropagation()}
              className="flex min-w-0 items-center gap-3 border-b border-dashed border-line py-1.5 text-[12px] hover:bg-white/[0.02]"
              initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ ...spring.soft, delay: 0.2 + i * 0.04 }}>
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: t.c }} />
              <span className="num shrink-0 text-faint">{r.sha}</span>
              <span className="truncate text-ink">{r.title}</span>
              <span className="num ml-auto shrink-0 text-[11px] text-faint">{dur(r.started, r.updated)} · {ago(r.updated)}</span>
            </motion.a>
          );
        })}
      </div>
      {app && (
        <div className="inner mt-auto flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2 text-[12px]">
          <span className="text-muted">Argo CD</span>
          <span className="text-ink">{app.name}</span>
          <span className={app.sync === "Synced" ? "text-green" : "text-amber"}>{app.sync}</span>
          <span className={app.health === "Healthy" ? "text-green" : "text-amber"}>{app.health}</span>
          <span className="num text-faint">rev {app.revision}</span>
          <span className="num ml-auto text-faint">部署 {app.history.length} 次 · 最近 {app.finished ? ago(app.finished) : "—"}</span>
        </div>
      )}
    </Card>
  );
}
