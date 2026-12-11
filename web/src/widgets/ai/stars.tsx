// Rising repositories (topic "stars", from star-monitor): GitHub and GitLab, stars gained in the
// window, with a 15-day bar sparkline of daily stars (−1 = no data that day).
import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Card } from "../../components/Card";
import { Num } from "../../components/Num";
import { Segmented } from "../../components/Segmented";
import { spring } from "../../lib/motion";
import type { StarRepo, StarsTopic } from "../../lib/types";

function Bars({ daily }: { daily: number[] }) {
  const vals = daily.map((v) => (v < 0 ? 0 : v));
  const max = Math.max(1, ...vals);
  return (
    <div className="flex h-7 w-24 shrink-0 items-end gap-[2px]">
      {daily.map((v, i) => (
        <motion.span key={i} className="flex-1 rounded-t-[2px]"
          style={{ height: `${Math.max(v < 0 ? 0.08 : v / max, 0.06) * 100}%`, background: v < 0 ? "rgb(255 255 255 / .06)" : "var(--color-amber)", originY: 1 }}
          initial={{ scaleY: 0 }} animate={{ scaleY: 1 }} transition={{ ...spring.soft, delay: 0.1 + i * 0.02 }} />
      ))}
    </div>
  );
}

function Row({ r, i }: { r: StarRepo; i: number }) {
  return (
    <motion.a layout href={r.url} target="_blank" rel="noopener" onClick={(e) => e.stopPropagation()}
      className="flex min-w-0 items-center gap-3 border-b border-dashed border-line py-2 hover:bg-white/[0.02]"
      initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} transition={{ ...spring.soft, delay: i * 0.04 }}>
      <span className="num w-4 shrink-0 text-[12px] text-faint">{i + 1}</span>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-[13px] text-ink">{r.name}</span>
          {r.spike && <span className="shrink-0 rounded bg-amber/15 px-1.5 text-[10px] text-amber">今日爆发</span>}
          {r.language && <span className="shrink-0 text-[10px] text-faint">{r.language}</span>}
        </div>
        {r.description && <div className="truncate text-[11px] text-faint">{r.description}</div>}
      </div>
      <Bars daily={r.daily} />
      <div className="w-20 shrink-0 text-right">
        <div className="num text-[14px] text-green">+<Num value={r.delta} format={(v) => Math.round(v).toLocaleString()} /></div>
        <div className="num text-[10px] text-faint">★ {r.stars.toLocaleString()}</div>
      </div>
    </motion.a>
  );
}

export function StarsCard({ d }: { d: StarsTopic }) {
  const [src, setSrc] = useState<"github" | "gitlab">("github");
  const list = d[src] ?? [];
  return (
    <Card id="stars" label={`stars // rising ${d.window}d`} className="lg:col-span-5"
      aside={<span onClick={(e) => e.stopPropagation()}>
        <Segmented id="stars-src" value={src} onChange={setSrc}
          options={[{ value: "github", label: "GitHub", count: d.github.length }, { value: "gitlab", label: "GitLab", count: d.gitlab.length }]} />
      </span>}>
      <div className="flex flex-col">
        <AnimatePresence mode="popLayout">
          {list.map((r, i) => <Row key={`${src}-${r.name}`} r={r} i={i} />)}
        </AnimatePresence>
        {!list.length && <div className="py-4 text-[12px] text-faint">$ 没有数据</div>}
      </div>
      <a href="https://stars.dev.example.com" target="_blank" rel="noopener" onClick={(e) => e.stopPropagation()}
        className="hit mt-auto text-[11px] text-faint hover:text-ink">完整榜单 stars.dev.example.com ↗</a>
    </Card>
  );
}
