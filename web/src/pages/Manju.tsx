// AI 漫剧: the end-to-end production status of orca02 ~/projects/ai-manju, data only (no frames, audio
// or video ever reach the dashboard: the protagonist has the user's own face).
//   now      — the current round, its ten-stage pipeline (分镜 → … → 发布), scripts running right now
//   gpu      — the 5090's ComfyUI queue and VRAM, the collector's freshness, the agents working on it
//   shots    — one row per shot: stage chips (底图 / 配音 / 首帧 + ArcFace gate / 口型音频 / 视频),
//              expands into the director's sheet (micro-action, board prompt, motion, continuity, L-cut)
//   script   — every line, who says it, emotion, candidates and whether one was picked
//   jobs     — GPU job statistics by kind and the newest jobs from metrics.jsonl
//   logs / history — log tails, earlier rounds and the episodes ready for Jellyfin
// Data: topic "manju" (backend/manju.py ← filehub ← orca02 ~/manju-monitor/status.json, every 15 s).
import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Boundary } from "../components/Boundary";
import { Card } from "../components/Card";
import { Num } from "../components/Num";
import { Segmented } from "../components/Segmented";
import { spring } from "../lib/motion";
import { useTopic } from "../lib/stream";
import type { AiLiveTopic, ManjuJob, ManjuRound, ManjuShot, ManjuStage, ManjuStageState, ManjuTopic } from "../lib/types";
import { ago } from "../widgets/ai/format";

const ST: Record<ManjuStageState, { label: string; color: string }> = {
  done: { label: "完成", color: "var(--color-green)" },
  running: { label: "进行中", color: "var(--color-blue)" },
  partial: { label: "部分", color: "var(--color-amber)" },
  pending: { label: "未开始", color: "var(--color-faint)" },
};
const GEN: Record<string, string> = { i2v: "图→视频", ia2v: "口型", t2v: "文→视频", it: "InfiniteTalk" };
const KIND: Record<string, string> = {
  plate: "场景底图", expr: "表情", emo_ref: "情绪参考", tts: "配音", board: "首帧", video: "视频", i2v: "视频", ia2v: "口型视频",
  assemble: "剪辑",
};

const mb = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${(b / 1e6).toFixed(1)} MB`);
const secs = (s: number) => (s >= 3600 ? `${(s / 3600).toFixed(1)} h` : s >= 60 ? `${Math.round(s / 60)} 分` : `${Math.round(s)} s`);

function Dot({ state, size = 8 }: { state: ManjuStageState; size?: number }) {
  const c = ST[state].color;
  return (
    <span className="relative inline-flex shrink-0" style={{ width: size, height: size }}>
      {state === "running" && <span className="live-ping absolute inline-flex h-full w-full rounded-full opacity-60" style={{ background: c }} />}
      <span className="relative inline-flex h-full w-full rounded-full" style={{ background: c }} />
    </span>
  );
}

function Skeleton({ className, h = 220 }: { className: string; h?: number }) {
  return <div className={`card mt-2 animate-pulse ${className}`} style={{ minHeight: h }} />;
}

// ---------------------------------------------------------------- now: round + pipeline

function progressOf(stages: ManjuStage[]) {
  // Each stage weighs the same; a stage counts its own fraction done.
  const parts = stages.map((s) => (s.total ? Math.min(1, s.done / s.total) : 0));
  return parts.length ? parts.reduce((a, b) => a + b, 0) / parts.length : 0;
}

function Pipeline({ stages }: { stages: ManjuStage[] }) {
  return (
    <ol className="scroll-thin grid grid-flow-col auto-cols-[minmax(62px,1fr)] gap-0 overflow-x-auto pb-1">
      {stages.map((s, i) => {
        const c = ST[s.state].color;
        const pct = s.total ? Math.min(1, s.done / s.total) : 0;
        return (
          <li key={s.key} className="relative flex min-w-0 flex-col items-center gap-1.5 px-1 text-center" title={s.note || undefined}>
            {i > 0 && <span aria-hidden className="absolute top-[11px] right-1/2 left-[-50%] h-px"
              style={{ background: stages[i - 1].state === "done" ? "var(--color-green)" : "var(--color-line)" }} />}
            <span className="relative z-10 flex h-[22px] w-[22px] items-center justify-center rounded-full border bg-[#110d23]"
              style={{ borderColor: c }}>
              {s.state === "done" ? <span className="text-[11px]" style={{ color: c }}>✓</span> : <Dot state={s.state} />}
            </span>
            <span className="text-[12.5px] text-ink">{s.label}</span>
            <span className="num text-[11px]" style={{ color: c }}>{s.total > 1 ? `${s.done}/${s.total}` : ST[s.state].label}</span>
            <span className="h-1 w-full max-w-[64px] overflow-hidden rounded-full bg-white/[0.06]">
              <span className="block h-full rounded-full" style={{ width: `${pct * 100}%`, background: c }} />
            </span>
            {s.note && <span className="w-full truncate text-[10.5px] text-faint">{s.note}</span>}
          </li>
        );
      })}
    </ol>
  );
}

function NowCard({ r, d }: { r: ManjuRound; d: ManjuTopic }) {
  const p = progressOf(r.stages);
  const active = r.stages.find((s) => s.state === "running") ?? r.stages.find((s) => s.state !== "done");
  return (
    <Card id="manju-now" label={`manju // ${r.id}`} className="lg:col-span-8"
      aside={<span className="text-[11px] text-faint">最近动作 {r.stats.last ? ago(r.stats.last) : "—"}</span>}>
      <div className="flex flex-wrap items-end gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1">
          <div className="truncate text-[17px] font-semibold text-ink">{r.title || r.id}</div>
          <div className="num text-[11.5px] text-faint">
            {r.w}×{r.h} · {r.fps} fps · {r.shots.length} 镜 · {r.lines.length} 句台词 · {r.chars.map((c) => c.name).join(" / ")}
          </div>
        </div>
        <div className="text-right">
          <Num value={p * 100} format={(v) => `${Math.round(v)}%`} className="num block text-[30px] leading-none font-semibold text-violet" />
          <span className="text-[11px] text-faint">{active ? `当前：${active.label}` : "全部完成"}</span>
        </div>
      </div>
      <Pipeline stages={r.stages} />
      <div className="flex flex-col gap-1">
        <div className="label">正在运行的脚本</div>
        {(d.procs ?? []).length ? (d.procs ?? []).map((pr) => (
          <div key={pr.pid} className="num flex items-center gap-2 text-[12px]">
            <Dot state="running" size={7} />
            <span className="text-ink">{pr.script}</span>
            {pr.sub && <span className="text-blue">{pr.sub}</span>}
            <span className="ml-auto text-faint">已跑 {secs(Date.now() / 1000 - pr.started)}</span>
          </div>
        )) : <div className="text-[12px] text-faint">没有生产脚本在跑</div>}
      </div>
    </Card>
  );
}

function GpuCard({ d }: { d: ManjuTopic }) {
  const c = d.comfy;
  const live = useTopic<AiLiveTopic>("ailive");
  const sessions = (live?.nodes ?? []).flatMap((n) => n.sessions.map((s) => ({ ...s, node: n.node })))
    .filter((s) => /manju|漫剧|ohana/i.test(`${s.project} ${s.title}`));
  const used = c?.vram_total_gb ? 1 - (c.vram_free_gb ?? 0) / c.vram_total_gb : 0;
  return (
    <Card id="manju-gpu" label="gpu // 5090 comfyui" className="lg:col-span-4"
      aside={<span className={`text-[11px] ${d.collector.ok ? "text-green" : "text-amber"}`}>采集 {d.collector.age}s 前</span>}>
      {c?.ok ? (
        <>
          <div className="grid grid-cols-2 gap-2">
            <div className="inner px-3 py-2.5">
              <div className="text-[12px] text-muted">运行 / 排队</div>
              <div className="num mt-1 text-[22px] font-semibold text-ink">{c.running ?? 0}<span className="text-faint"> / {c.pending ?? 0}</span></div>
            </div>
            <div className="inner px-3 py-2.5">
              <div className="text-[12px] text-muted">显存已用</div>
              <div className="num mt-1 text-[22px] font-semibold text-ink">{Math.round(used * 100)}%</div>
            </div>
          </div>
          <div>
            <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
              <div className="h-full rounded-full bg-gradient-to-r from-violet to-blue" style={{ width: `${used * 100}%` }} />
            </div>
            <div className="num mt-1 text-[11px] text-faint">{c.gpu} · 空闲 {c.vram_free_gb} / {c.vram_total_gb} GB · ComfyUI {c.version}</div>
          </div>
        </>
      ) : <div className="text-[13px] text-amber">$ 5090 不可达{c?.error ? `（${c.error}）` : ""}，可能关机了</div>}
      <div className="flex flex-col gap-1">
        <div className="label">在做这件事的 agent</div>
        {sessions.length ? sessions.slice(0, 5).map((s) => (
          <div key={`${s.node}${s.id}`} className="flex min-w-0 items-center gap-2 text-[12px]">
            <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${s.state === "running" ? "bg-green" : s.state === "background" ? "bg-cyan" : "bg-faint"}`} />
            <span className="num shrink-0 text-faint">{s.node}</span>
            <span className="truncate text-ink">{s.title || s.project}</span>
          </div>
        )) : <div className="text-[12px] text-faint">没有相关会话</div>}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- shots

function Chip({ ok, label, title }: { ok: boolean | null; label: string; title?: string }) {
  if (ok === null) return <span className="w-[46px] shrink-0 text-center text-[11px] text-white/15">—</span>;
  return (
    <span title={title} className="w-[46px] shrink-0 rounded-md border px-1 py-0.5 text-center text-[11px]"
      style={ok ? { color: "var(--color-green)", borderColor: "color-mix(in srgb, var(--color-green) 35%, transparent)" }
        : { color: "var(--color-faint)", borderColor: "var(--color-line)" }}>
      {label}
    </span>
  );
}

function ShotDetail({ s, lines }: { s: ManjuShot; lines: ManjuRound["lines"] }) {
  const said = lines.filter((l) => s.lines.includes(l.id));
  // Spec values come from hand-written JSON: a list or object (anchors, props) is shown as text, not rendered.
  const kv = (k: string, raw?: unknown) => {
    const v = raw == null ? "" : typeof raw === "string" ? raw : Array.isArray(raw) ? raw.map(String).join("、") : JSON.stringify(raw);
    return v && v !== "—" ? (
      <div key={k} className="grid grid-cols-[72px_minmax(0,1fr)] gap-2 text-[12.5px]"><span className="text-faint">{k}</span><span className="text-muted [overflow-wrap:anywhere]">{v}</span></div>
    ) : null;
  };
  return (
    <div className="grid gap-4 pb-4 lg:grid-cols-2">
      <div className="flex min-w-0 flex-col gap-1.5">
        {kv("微动作", s.micro)}
        {said.map((l) => kv(l.id, `${l.who}（${l.emo}）：${l.text}`))}
        {kv("说话人", s.speaker)}
        {kv("听者", s.listener)}
        {kv("L-cut", s.lcut)}
        {kv("节奏", s.gap)}
        {kv("首帧提示", s.board_prompt)}
        {kv("运动", s.motion)}
      </div>
      <div className="flex min-w-0 flex-col gap-1.5">
        {s.cont && Object.entries(s.cont).map(([k, v]) => kv({ left: "站位", right: "站位", facing: "朝向", anchors: "背景锚点", props: "道具", light: "光", id_mark: "辨识" }[k] ?? k, v))}
        <div className="mt-1 grid grid-cols-[72px_minmax(0,1fr)] gap-2 text-[12.5px]">
          <span className="text-faint">首帧</span>
          <span className="num text-muted">
            {s.boards} 张候选 · 抽了 {s.board_tries} 次{s.board_gate !== null && <> · 卡口 <span className={s.board_gate ? "text-green" : "text-red"}>{s.board_gate ? "通过" : "未过"}</span></>}
            {s.board_score && <> · {Object.entries(s.board_score).map(([k, v]) => `${k} ${v.toFixed(2)}`).join(" / ")}</>}
          </span>
        </div>
        {kv("视频", s.video ? `${s.video.file} · ${mb(s.video.size)} · ${ago(s.video.mtime)}${s.video.n > 1 ? ` · 共 ${s.video.n} 版` : ""}` : "还没有")}
      </div>
    </div>
  );
}

function ShotsCard({ r }: { r: ManjuRound }) {
  const [open, setOpen] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "face" | "lip" | "todo">("all");
  const shown = r.shots.filter((s) => filter === "all" ? true : filter === "face" ? s.face : filter === "lip" ? s.gen === "ia2v" : !s.video);
  return (
    <Card id="manju-shots" label="shots // 逐镜进度" className="lg:col-span-12"
      aside={<span onClick={(e) => e.stopPropagation()}><Segmented id="manju-shot-filter" value={filter} onChange={setFilter} options={[
        { value: "all", label: "全部", count: r.shots.length },
        { value: "lip", label: "口型", count: r.shots.filter((s) => s.gen === "ia2v").length },
        { value: "face", label: "有脸", count: r.shots.filter((s) => s.face).length },
        { value: "todo", label: "未出视频", count: r.shots.filter((s) => !s.video).length },
      ]} /></span>}>
      <div className="scroll-thin overflow-x-auto">
        <div className="min-w-[760px]">
          <div className="label flex items-center gap-2 border-b border-line pb-2">
            <span className="w-10 shrink-0">镜头</span><span className="w-[88px] shrink-0">景别 · 生成</span>
            <span className="min-w-0 flex-1">画面 / 台词</span>
            <span className="w-[46px] shrink-0 text-center">底图</span><span className="w-[46px] shrink-0 text-center">配音</span>
            <span className="w-[46px] shrink-0 text-center">首帧</span><span className="w-[46px] shrink-0 text-center">口型音</span>
            <span className="w-[46px] shrink-0 text-center">视频</span><span className="w-14 shrink-0 text-right">时长</span>
          </div>
          {shown.map((s) => {
            const line = r.lines.find((l) => s.lines.includes(l.id));
            return (
              <div key={s.id} className="border-b border-dashed border-line last:border-b-0">
                <button onClick={() => setOpen(open === s.id ? null : s.id)} aria-expanded={open === s.id}
                  className="flex w-full items-center gap-2 py-2 text-left transition hover:bg-white/[0.02]">
                  <span className="num w-10 shrink-0 text-[12px] text-violet">{s.id}</span>
                  <span className="num w-[88px] shrink-0 truncate text-[11.5px] text-muted">{s.size} · {GEN[s.gen ?? ""] ?? s.gen}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] text-ink">{s.micro}</span>
                    <span className="block truncate text-[11.5px] text-faint">{line ? `${line.who}：${line.text}` : s.scene}</span>
                  </span>
                  <Chip ok={s.plate} label={s.plate ? "✓" : "…"} title={s.scene} />
                  <Chip ok={s.audio} label={s.audio ? "✓" : "…"} />
                  <Chip ok={s.boards > 0 && s.board_gate !== false} label={s.boards ? (s.board_gate === false ? "未过" : `${s.boards}`) : "…"}
                    title={s.board_gate === null ? undefined : s.board_gate ? "ArcFace 通过" : "ArcFace 未过"} />
                  <Chip ok={s.shot_audio} label={s.shot_audio ? "✓" : "…"} />
                  <Chip ok={!!s.video} label={s.video ? "✓" : "…"} />
                  <span className="num w-14 shrink-0 text-right text-[11.5px] text-faint">{(s.tl?.dur ?? s.plan_s ?? 0).toFixed(1)}s</span>
                </button>
                <AnimatePresence>
                  {open === s.id && (
                    <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                      transition={spring.soft} className="overflow-hidden pl-12">
                      <ShotDetail s={s} lines={r.lines} />
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            );
          })}
        </div>
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- script, jobs, logs, history

function ScriptCard({ r }: { r: ManjuRound }) {
  return (
    <Card id="manju-script" label="script // 台词与配音" className="lg:col-span-7"
      aside={<span className="text-[11px] text-faint">已选 {r.lines.filter((l) => l.picked).length}/{r.lines.length}</span>}>
      <div className="flex flex-col">
        {r.lines.map((l) => (
          <div key={l.id} className="flex min-w-0 items-baseline gap-2 border-t border-dashed border-line py-1.5 text-[12.5px] first:border-t-0">
            <span className="num w-7 shrink-0 text-violet">{l.id}</span>
            <span className="w-12 shrink-0 truncate text-muted">{l.who}</span>
            <span className="num w-8 shrink-0 text-[11px] text-faint">{l.kind === "os" ? "画外" : "画内"}</span>
            <span className="min-w-0 flex-1 truncate text-ink" title={l.note}>{l.text}</span>
            <span className="num shrink-0 text-[11px] text-cyan">{l.emo}</span>
            <span className={`num w-14 shrink-0 text-right text-[11px] ${l.picked ? "text-green" : "text-faint"}`}>{l.picked ? "✓ 已选" : `${l.cands} 候选`}</span>
          </div>
        ))}
      </div>
      {!!r.chars.length && (
        <div className="grid gap-2 sm:grid-cols-2">
          {r.chars.map((c) => (
            <div key={c.name} className="inner px-3 py-2 text-[12px]">
              <div className="text-ink">{c.name}</div>
              <div className="text-faint">{c.outfit}</div>
              <div className="text-faint">{c.id_mark}</div>
              {!!c.expr.length && <div className="num mt-1 text-[11px] text-cyan">{c.expr.join(" · ")}</div>}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function JobRow({ j }: { j: ManjuJob }) {
  const ok = j.status === "success" || j.status === "";
  return (
    <div className="flex min-w-0 items-baseline gap-2 border-t border-dashed border-line py-1 text-[11.5px] first:border-t-0">
      <span className="num w-12 shrink-0 text-faint">{j.t ? new Date(j.t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : ""}</span>
      <span className={`shrink-0 ${ok ? "text-green" : "text-red"}`}>{ok ? "✓" : "✗"}</span>
      <span className="w-16 shrink-0 truncate text-muted">{KIND[j.kind] ?? j.kind}</span>
      <span className="min-w-0 flex-1 truncate text-ink" title={j.model}>{j.tag || j.shot}</span>
      {j.gate !== null && j.gate !== undefined && <span className={`shrink-0 ${j.gate ? "text-green" : "text-red"}`} title={j.gate_note ?? undefined}>{j.gate ? "卡口✓" : "卡口✗"}</span>}
      {j.frames_ok === false && <span className="shrink-0 text-amber" title="帧数和预期不一致">帧数</span>}
      <span className="num w-12 shrink-0 text-right text-faint">{j.exec_s != null ? `${j.exec_s.toFixed(1)}s` : ""}</span>
    </div>
  );
}

function JobsCard({ r }: { r: ManjuRound }) {
  const st = r.stats;
  const kinds = Object.entries(st.by_kind).sort((a, b) => b[1].exec_s - a[1].exec_s);
  const maxS = Math.max(1, ...kinds.map(([, k]) => k.exec_s));
  return (
    <Card id="manju-jobs" label="jobs // gpu 任务" className="lg:col-span-5"
      aside={<span className="text-[11px] text-faint">{st.first ? `从 ${ago(st.first)} 开始` : ""}</span>}>
      <div className="grid grid-cols-4 gap-2">
        {[["任务", st.jobs], ["失败", st.failed], ["GPU", -1], ["卡口通过", -2]].map(([k, v]) => (
          <div key={k as string} className="inner px-2.5 py-2">
            <div className="text-[11px] text-muted">{k}</div>
            <div className={`num mt-0.5 text-[17px] font-semibold ${k === "失败" && st.failed ? "text-red" : "text-ink"}`}>
              {v === -1 ? secs(st.gpu_s) : v === -2 ? `${st.gate_pass}/${st.gate_total}` : v}
            </div>
          </div>
        ))}
      </div>
      <div className="flex flex-col gap-1">
        {kinds.map(([k, v]) => (
          <div key={k} className="grid grid-cols-[64px_minmax(0,1fr)_88px] items-center gap-2 text-[11.5px]">
            <span className="truncate text-muted">{KIND[k] ?? k}</span>
            <span className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
              <span className="block h-full rounded-full bg-violet" style={{ width: `${(v.exec_s / maxS) * 100}%` }} />
            </span>
            <span className="num text-right text-faint">{v.n} 个 · {secs(v.exec_s)}{v.fail ? <span className="text-red"> · ✗{v.fail}</span> : ""}</span>
          </div>
        ))}
      </div>
      <div tabIndex={0} role="region" aria-label="最近的 GPU 任务" className="scroll-thin flex max-h-64 flex-col overflow-y-auto">
        {r.jobs.map((j, i) => <JobRow key={`${j.t}-${i}`} j={j} />)}
      </div>
    </Card>
  );
}

function LogsCard({ r }: { r: ManjuRound }) {
  return (
    <Card id="manju-logs" label="logs // tail" className="lg:col-span-6">
      <div className="flex flex-col gap-3">
        {r.logs.map((l) => (
          <div key={l.name}>
            <div className="num flex text-[11.5px]"><span className="text-violet">{l.name}</span><span className="ml-auto text-faint">{ago(l.mtime)}</span></div>
            <pre className="inner scroll-thin mt-1 max-h-32 overflow-auto px-2.5 py-1.5 text-[11px] leading-relaxed text-muted">{l.tail.join("\n") || "（空）"}</pre>
          </div>
        ))}
        {!r.logs.length && <div className="text-[12px] text-faint">没有日志</div>}
      </div>
    </Card>
  );
}

function HistoryCard({ d }: { d: ManjuTopic }) {
  return (
    <Card id="manju-history" label="history // 轮次与成片" className="lg:col-span-6">
      {(d.series ?? []).map((s) => (
        <div key={s.title}>
          <div className="label mb-1">{s.title} · 已出成片</div>
          {s.episodes.map((e) => (
            <div key={`${e.code}${e.name}`} className="flex min-w-0 items-baseline gap-2 border-t border-dashed border-line py-1.5 text-[12.5px] first:border-t-0">
              <span className="num shrink-0 text-violet">{e.code}</span>
              <span className="min-w-0 flex-1 truncate text-ink">{e.name}</span>
              {e.srt && <span className="shrink-0 text-[11px] text-faint">字幕</span>}
              <span className="num shrink-0 text-[11px] text-faint">{mb(e.size)}</span>
              <span className="num w-20 shrink-0 text-right text-[11px] text-faint">{ago(e.mtime)}</span>
            </div>
          ))}
        </div>
      ))}
      <div>
        <div className="label mb-1">制作轮次</div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {(d.rounds ?? []).map((r) => (
            <div key={r.id} className={`inner px-2.5 py-2 ${r.id === d.current?.id ? "border-violet/50" : ""}`}>
              <div className="num text-[13px] text-ink">{r.id}{r.id === d.current?.id && <span className="text-violet"> ●</span>}</div>
              <div className="num text-[11px] text-faint">{r.shots ? `${r.shots} 镜` : "—"} · {ago(r.updated)}</div>
            </div>
          ))}
        </div>
      </div>
    </Card>
  );
}

export default function Manju() {
  const d = useTopic<ManjuTopic>("manju");
  if (!d) return <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12"><Skeleton className="lg:col-span-8" /><Skeleton className="lg:col-span-4" /><Skeleton className="lg:col-span-12" h={420} /></div>;
  if (!d.ok || !d.collector) {
    return <div className="card relative mt-2 flex min-h-[160px] items-center justify-center p-5"><span className="chip">manju</span>
      <span className="num text-[12px] text-faint">$ {d.error || "数据暂时不可用"}</span></div>;
  }
  const r = d.current;
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      {(!d.collector.ok || d.stale) && (
        <div className="num text-[12px] text-amber lg:col-span-12">
          $ {d.collector.error ? `采集器出错：${d.collector.error}` : `orca02 的采集器 ${d.collector.age}s 没有更新，下面是最后一次的数据`}
        </div>
      )}
      {r ? (
        <>
          <Boundary label="manju // now" className="card mt-2 lg:col-span-8"><NowCard r={r} d={d} /></Boundary>
          <Boundary label="manju // gpu" className="card mt-2 lg:col-span-4"><GpuCard d={d} /></Boundary>
          <Boundary label="manju // shots" className="card mt-2 lg:col-span-12"><ShotsCard r={r} /></Boundary>
          <Boundary label="manju // script" className="card mt-2 lg:col-span-7"><ScriptCard r={r} /></Boundary>
          <Boundary label="manju // jobs" className="card mt-2 lg:col-span-5"><JobsCard r={r} /></Boundary>
          <Boundary label="manju // logs" className="card mt-2 lg:col-span-6"><LogsCard r={r} /></Boundary>
        </>
      ) : <div className="text-[13px] text-faint lg:col-span-12">还没有可以逐镜跟踪的轮次（需要 build/&lt;轮次&gt;/shots_&lt;轮次&gt;.json）</div>}
      <Boundary label="manju // history" className={`card mt-2 ${r ? "lg:col-span-6" : "lg:col-span-12"}`}><HistoryCard d={d} /></Boundary>
    </div>
  );
}
