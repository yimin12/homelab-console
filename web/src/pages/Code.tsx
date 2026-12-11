// 代码: the repositories that deploy, what is happening in each, and how far every recent commit has got
// (提交 → 检查 → 镜像 → 扫描 → 部署 → 运行). Read only: every button links out to Forgejo or Argo CD.
// Topic "code" (backend/repos.py). The dot funnel, headline numbers and the one-line summary are all
// computed here from the commits, so switching 7 / 14 / 30 days needs no round trip.
import { useMemo, useState, type CSSProperties } from "react";
import { Card } from "../components/Card";
import { Pending } from "../components/Pending";
import { Segmented } from "../components/Segmented";
import { IconCode } from "../components/icons";
import { useFinanceTopic } from "../lib/admin";
import type { CodeCommit, CodeRepo, CodeStageName, CodeStageState, CodeTopic, ContribTopic } from "../lib/types";
import { ContribGraph, ContribHours, contribStats } from "../widgets/contrib";

export const STAGES: { id: CodeStageName; label: string }[] = [
  { id: "commit", label: "提交" }, { id: "check", label: "检查" }, { id: "image", label: "镜像" },
  { id: "scan", label: "扫描" }, { id: "deploy", label: "部署" }, { id: "live", label: "运行" },
];
// One colour per repository (red stays reserved for failures, amber for stuck).
export const REPO_COLOR: Record<string, string> = {
  "star-monitor": "var(--color-orange)", "homelab-dashboard": "var(--color-blue)", "homelab-agents": "var(--color-green)",
  "mch-brain": "var(--color-purple)", "homelab-k3s": "var(--color-cyan)",
};
const color = (id: string) => REPO_COLOR[id] ?? "var(--color-violet)";
const initials = (label: string) => {
  const parts = label.split(/[-\s]+/).filter(Boolean);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : label.slice(0, 2)).toUpperCase();
};

export function dur(s: number | null | undefined) {
  if (s == null || !Number.isFinite(s)) return "—";
  s = Math.max(0, Math.round(s));
  if (s < 60) return `${s} 秒`;
  if (s < 3600) return s < 600 ? `${Math.floor(s / 60)} 分 ${s % 60} 秒` : `${Math.round(s / 60)} 分钟`;
  if (s < 86400) return `${(s / 3600).toFixed(s < 36000 ? 1 : 0)} 小时`;
  return `${(s / 86400).toFixed(1)} 天`;
}
export function ago(t: number | null | undefined, now = Date.now() / 1000) {
  if (!t) return "—";
  const s = Math.max(0, now - t);
  if (s < 60) return "刚刚";
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
  return `${dur(s)}前`;
}
const median = (xs: number[]) => {
  if (!xs.length) return null;
  const a = [...xs].sort((x, y) => x - y);
  const m = a.length >> 1;
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
};

type Dot = { repo: CodeRepo; c: CodeCommit; s: CodeStageState; stuck: boolean };
type Mode = "repo" | "stage";
type Days = "7" | "14" | "30";

const RANK: Record<string, number> = { done: 0, skipped: 0, unknown: 1, running: 2, waiting: 2, stuck: 3, failed: 4, cancelled: 5 };
const STATE_LABEL: Record<string, string> = {
  done: "通过", skipped: "跳过", unknown: "无记录", running: "进行中", waiting: "等待", failed: "失败", cancelled: "已取消", stuck: "卡住",
};

// A dot's look. Repo mode: the repository's colour; stage mode: the state's colour. Either way hollow =
// waiting or running, dashed = stuck, red = failed, faint = no record (before the CI moved to Forgejo).
function dotStyle(d: Dot, mode: Mode): CSSProperties {
  const st = d.stuck ? "stuck" : d.s ?? "";
  const base = mode === "repo" ? color(d.repo.id)
    : st === "done" || st === "skipped" ? "var(--color-green)" : st === "stuck" ? "var(--color-amber)" : "var(--color-blue)";
  if (st === "failed") return { background: "var(--color-red)" };
  if (st === "cancelled") return { border: "1.5px solid var(--color-faint)", opacity: 0.6 };
  if (st === "unknown") return { background: mode === "repo" ? base : "var(--color-faint)", opacity: 0.32 };
  if (st === "stuck") return { border: `1.5px dashed ${base}` };
  if (st === "running" || st === "waiting") return { border: `1.5px solid ${base}` };
  return { background: base };
}

type StageStat = { recovered: number; reached: number; pipeline: number; passed: number; active: number; stuck: number; failed: number; unknown: number; avg: number | null; manual: number };

function stageStats(dots: Dot[], k: number): StageStat {
  const durs: number[] = [];
  const st: StageStat = { recovered: 0, reached: dots.length, pipeline: 0, passed: 0, active: 0, stuck: 0, failed: 0, unknown: 0, avg: null, manual: 0 };
  for (const d of dots) {
    if (d.repo.manual) st.manual++;
    else st.pipeline++;
    if (d.stuck) st.stuck++;
    else if (d.s === "done" || d.s === "skipped") {
      st.passed++;
      if (d.s === "skipped" && d.c.recovered) st.recovered++;
    }
    else if (d.s === "running" || d.s === "waiting") st.active++;
    else if (d.s === "failed") st.failed++;
    else if (d.s === "unknown") st.unknown++;
    if (k > 0 && d.s === "done" && !d.c.legacy) {
      const [, start, end] = d.c.stages[k];
      // 运行 counts from the end of 部署 (Argo CD's sync), every other stage from its own start.
      const from = k === 5 ? d.c.stages[4][2] : start;
      if (from && end && end >= from) durs.push(end - from);
    }
  }
  st.avg = durs.length ? durs.reduce((a, b) => a + b, 0) / durs.length : null;
  return st;
}

function tipText(label: string, k: number, s: StageStat) {
  const parts = [label];
  if (k === 0) parts.push(`${s.reached} 次提交`);
  else {
    parts.push(`通过 ${s.passed}`);
    if (s.active) parts.push(`进行中 ${s.active}`);
    if (s.stuck) parts.push(`卡住 ${s.stuck}`);
    if (s.failed) parts.push(`失败 ${s.failed}`);
    if (s.recovered) parts.push(`失败后修复 ${s.recovered}`);
    if (s.unknown) parts.push(`无记录 ${s.unknown}`);
    if (s.avg != null) parts.push(`平均 ${dur(s.avg)}`);
  }
  return parts.join(" · ");
}

function Funnel({ repos, commits, mode }: { repos: CodeRepo[]; commits: { repo: CodeRepo; c: CodeCommit }[]; mode: Mode }) {
  const [tip, setTip] = useState<number | null>(null);
  const columns = STAGES.map((_, k) => {
    const dots: Dot[] = [];
    for (const { repo, c } of commits) {
      const s = c.stages[k][0];
      if (s == null || s === "na") continue;
      dots.push({ repo, c, s, stuck: c.stuck === STAGES[k].id });
    }
    const order = new Map(repos.map((r, i) => [r.id, i]));
    dots.sort((a, b) => (RANK[a.stuck ? "stuck" : a.s ?? ""] ?? 0) - (RANK[b.stuck ? "stuck" : b.s ?? ""] ?? 0)
      || (order.get(a.repo.id) ?? 0) - (order.get(b.repo.id) ?? 0) || (a.c.at ?? 0) - (b.c.at ?? 0));
    return { dots, stat: stageStats(dots, k) };
  });
  return (
    <div className="relative">
      <div className="mb-3 flex flex-wrap items-center justify-end gap-x-4 gap-y-1 text-[11px] text-faint">
        <span className="flex items-center gap-1.5"><i className="inline-block h-2 w-2 rounded-full border-[1.5px] border-muted" />等待或进行中</span>
        <span className="flex items-center gap-1.5"><i className="inline-block h-2 w-2 rounded-full border-[1.5px] border-dashed border-amber" />卡住</span>
        <span className="flex items-center gap-1.5"><i className="inline-block h-2 w-2 rounded-full bg-red" />失败</span>
        <span className="flex items-center gap-1.5"><i className="inline-block h-2 w-2 rounded-full bg-muted opacity-35" />无记录</span>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-6 sm:items-end sm:gap-4">
        {columns.map(({ dots, stat }, k) => {
          const prev = k > 0 ? columns[k - 1].stat.pipeline : 0;
          const text = tipText(STAGES[k].label, k, stat);
          return (
            <div key={STAGES[k].id} tabIndex={0} role="group" aria-label={text}
              onMouseEnter={() => setTip(k)} onMouseLeave={() => setTip((t) => (t === k ? null : t))}
              onFocus={() => setTip(k)} onBlur={() => setTip((t) => (t === k ? null : t))}
              onClick={() => setTip((t) => (t === k ? null : k))}
              className="relative grid min-w-0 grid-cols-[76px_minmax(0,1fr)] items-center gap-3 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-violet sm:flex sm:flex-col-reverse sm:items-stretch sm:gap-2">
              <div className="min-w-0 sm:border-t sm:border-line sm:pt-2">
                <div className="flex items-baseline gap-1.5 whitespace-nowrap">
                  <span className="text-[13px] font-semibold text-ink">{STAGES[k].label}</span>
                  <span className="num text-[12px] text-muted">{k === 0 ? stat.reached : stat.pipeline}</span>
                </div>
                <div className="truncate text-[11px] text-faint">
                  {k === 0 ? (stat.manual ? `${stat.manual} 个无流水线` : "全部仓库")
                    : prev ? <span className={stat.failed ? "text-red" : ""}>{Math.round((stat.pipeline / prev) * 100)}% 来自{STAGES[k - 1].label}</span> : "—"}
                </div>
              </div>
              <div className="flex min-h-2 flex-wrap content-start gap-[3px] sm:flex-wrap-reverse sm:content-start">
                {dots.map((d) => (
                  <span key={`${d.repo.id}-${d.c.sha}`} className="block h-2 w-2 shrink-0 rounded-full" style={dotStyle(d, mode)}
                    title={`${d.repo.label} ${d.c.sha.slice(0, 7)} · ${d.c.title} · ${STATE_LABEL[d.stuck ? "stuck" : d.s ?? ""] ?? ""}`} />
                ))}
              </div>
              {tip === k && (
                <div role="tooltip" className="pop pointer-events-none absolute bottom-full left-0 z-20 mb-2 rounded-lg border border-line bg-[#0c0919] px-3 py-2 text-[12px] whitespace-nowrap text-ink shadow-[0_8px_24px_-8px_rgb(0_0_0/0.8)] sm:left-1/2 sm:-translate-x-1/2">
                  <span className="text-muted">{STAGES[k].label}</span>
                  <span className="num"> · {text.split(" · ").slice(1).join(" · ")}</span>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// Push → running, one sample per pipeline run (a push of several commits is one run).
function pushToLive(items: { repo: CodeRepo; c: CodeCommit }[]) {
  const seen = new Map<string, number>();
  for (const { repo, c } of items) {
    if (c.legacy || repo.manual || c.run == null) continue;
    const live = c.stages[5];
    if (live[0] !== "done" || !live[2] || !c.pushed) continue;
    const key = `${repo.id}#${c.run}`;
    if (!seen.has(key)) seen.set(key, live[2] - c.pushed);
  }
  return median([...seen.values()].filter((x) => x >= 0));
}
function ciTime(items: { repo: CodeRepo; c: CodeCommit }[]) {
  const seen = new Map<string, number>();
  for (const { repo, c } of items) {
    const [s, start, end] = c.stages[1];
    if (s === "done" && start && end && c.run != null) seen.set(`${repo.id}#${c.run}`, end - start);
  }
  return median([...seen.values()]);
}

function Headline({ repos, cur, prev }: { repos: CodeRepo[]; cur: { repo: CodeRepo; c: CodeCommit }[]; prev: { repo: CodeRepo; c: CodeCommit }[] }) {
  const m = pushToLive(cur);
  const p = pushToLive(prev);
  const delta = m != null && p != null ? m - p : null;
  const pipe = cur.filter(({ repo, c }) => !repo.manual && !c.legacy);
  const live = pipe.filter(({ c }) => c.stages[5][0] === "done").length;
  const weekFails = repos.reduce((n, r) => n + (r.fails_7d ?? 0), 0); // failed pipeline runs, 7 days
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <div className="label uppercase">推送到上线 · 中位数</div>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <span className="num text-[34px] leading-none font-semibold text-ink sm:text-[40px]">{dur(m)}</span>
          {delta != null && Math.abs(delta) >= 1 && (
            <span className={`num rounded-full px-2.5 py-1 text-[12px] ${delta < 0 ? "bg-green/15 text-green" : "bg-pink/15 text-pink"}`}>
              {delta < 0 ? "−" : "+"}{dur(Math.abs(delta))} vs 上一期
            </span>
          )}
          {delta == null && <span className="rounded-full bg-white/[0.05] px-2.5 py-1 text-[12px] text-faint">上一期没有数据</span>}
        </div>
      </div>
      <div className="flex divide-x divide-line">
        {([
          [pipe.length ? `${Math.round((live / pipe.length) * 100)}%` : "—", "提交到上线", live < pipe.length ? "text-amber" : "text-green"],
          [dur(ciTime(cur)), "检查中位数", "text-ink"],
          [String(weekFails), "7 天失败运行", weekFails ? "text-red" : "text-ink"],
        ] as [string, string, string][]).map(([v, l, cls]) => (
          <div key={l} className="px-4 first:pl-0 last:pr-0">
            <div className={`num text-[20px] leading-tight font-semibold ${cls}`}>{v}</div>
            <div className="text-[11px] whitespace-nowrap text-faint">{l}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

// The one-line summary, by rules (no model): what is stuck or failing, else when the last release went out.
export function summaryLine(repos: CodeRepo[], now: number): { text: string; tone: "ok" | "warn" | "error" } {
  const bits: string[] = [];
  const stuck = new Map<string, string[]>();
  for (const r of repos) if (r.tone === "warn" && r.chip) stuck.set(r.chip, [...(stuck.get(r.chip) ?? []), r.label]);
  for (const [chip, names] of stuck) bits.push(names.length > 1 ? `${names.length} 个仓库${chip}` : `${names[0]} ${chip}`);
  const failing = repos.filter((r) => r.tone === "error");
  for (const r of failing) bits.push(`${r.label} ${r.chip}`);
  const busy = repos.filter((r) => r.tone === "busy");
  if (busy.length) bits.push(busy.length > 1 ? `${busy.length} 个仓库正在上线` : `${busy[0].label} 正在上线`);
  let last: { at: number; repo: string } | null = null;
  for (const r of repos) for (const c of r.commits) {
    const e = c.stages[5][2];
    if (c.stages[5][0] === "done" && e && (!last || e > last.at)) last = { at: e, repo: r.label };
  }
  if (!bits.length) {
    const n = repos.filter((r) => !r.manual).length;
    bits.push(`${n} 条流水线都正常${last ? `，最近一次上线 ${ago(last.at, now)}（${last.repo}）` : ""}`);
  }
  const prs = repos.flatMap((r) => r.prs.items.map((p) => ({ ...p, repo: r.label })));
  const old = prs.filter((p) => p.at && now - p.at > 86400).sort((a, b) => (a.at ?? 0) - (b.at ?? 0));
  if (old.length) bits.push(`${old.length} 个 PR 开了超过一天，最久的是 ${old[0].repo} #${old[0].n}`);
  return { text: bits.join("；"), tone: failing.length ? "error" : stuck.size ? "warn" : "ok" };
}

const TONE: Record<string, string> = {
  ok: "bg-green/12 text-green", busy: "bg-blue/15 text-blue", warn: "bg-amber/15 text-amber", error: "bg-red/15 text-red", muted: "text-faint",
};
const RUN_COLOR: Record<string, string> = { done: "bg-green", failed: "bg-red", cancelled: "bg-faint/50", running: "bg-blue" };
const KIND: Record<string, string> = { claude: "Claude", codex: "Codex", agent: "Agent" };

function RepoRow({ r, now }: { r: CodeRepo; now: number }) {
  const runs = [...r.runs].reverse(); // oldest → newest, left to right
  const fails = r.runs.filter((x) => x.status === "failed").length;
  const latestRun = r.runs[0];
  const w = r.work[0];
  return (
    <div className="grid grid-cols-[40px_minmax(0,1fr)] items-center gap-x-3 gap-y-2 border-t border-line py-3.5 first:border-t-0 lg:grid-cols-[40px_minmax(0,1.25fr)_minmax(0,1fr)_minmax(0,1.1fr)_auto]">
      <span className="flex h-10 w-10 items-center justify-center rounded-full text-[13px] font-semibold"
        style={{ color: color(r.id), background: `color-mix(in srgb, ${color(r.id)} 18%, transparent)`, boxShadow: `inset 0 0 0 1px color-mix(in srgb, ${color(r.id)} 35%, transparent)` }}>
        {initials(r.label)}
      </span>
      <div className="min-w-0">
        <div className="flex items-baseline gap-2">
          <a href={r.url} target="_blank" rel="noreferrer" className="hit truncate text-[14px] font-semibold text-ink hover:underline">{r.label}</a>
          {r.argo && (
            <span className={`num shrink-0 text-[10.5px] ${r.argo.health === "Healthy" && r.argo.sync === "Synced" ? "text-faint" : "text-amber"}`}>
              {r.argo.sync} · {r.argo.health}
            </span>
          )}
        </div>
        <div className="truncate text-[12px] text-faint">{r.error ?? r.desc}</div>
      </div>
      <div className="col-start-2 min-w-0 lg:col-start-auto">
        {r.manual ? (
          <div className="text-[12px] text-faint">没有流水线 · 最近提交 <span className="num text-muted">{ago(r.commits[0]?.at, now)}</span></div>
        ) : (
          <>
            <div className="flex gap-1" aria-label={`最近 ${r.runs.length} 次运行，${fails} 次失败`}>
              {Array.from({ length: 8 }, (_, i) => {
                const run = runs[i - (8 - runs.length)];
                return run ? (
                  <a key={i} href={run.url} target="_blank" rel="noreferrer" title={`#${run.n} ${run.sha} · ${run.title} · ${STATE_LABEL[run.status] ?? run.status}`}
                    className={`hit block h-2 w-5 rounded-full ${RUN_COLOR[run.status] ?? "bg-faint/50"} transition-opacity hover:opacity-70`} />
                ) : <span key={i} className="block h-2 w-5 rounded-full bg-white/[0.07]" />;
              })}
            </div>
            <div className="mt-1 text-[12px] text-faint">
              <span className="num text-muted">{r.runs.length}</span> 次运行{fails ? <> · <span className="text-red">{fails} 次失败</span></> : ""} · 最近 <span className="num text-muted">{ago(latestRun?.at, now)}</span>
            </div>
          </>
        )}
      </div>
      <div className="col-start-2 min-w-0 text-[12px] lg:col-start-auto">
        <div className="text-faint">
          {r.prs.open ? <><span className="num text-muted">{r.prs.open}</span> 个 PR · 最久 <span className={`num ${r.prs.oldest && now - r.prs.oldest > 3 * 86400 ? "text-amber" : "text-muted"}`}>{ago(r.prs.oldest, now).replace(/前$/, "")}</span></> : "没有待合并的 PR"}
        </div>
        <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-faint" title={r.work.map((x) => `${KIND[x.kind] ?? x.kind} · ${x.title}${x.node ? ` (${x.node})` : ""}`).join("\n")}>
          {w ? (
            <>
              <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${w.state === "running" || w.state === "progress" ? "bg-green" : "bg-blue"}`} />
              <span className="shrink-0 text-muted">{KIND[w.kind] ?? w.kind}</span>
              <span className="truncate">{w.title || "（无标题）"}</span>
              {r.work.length > 1 && <span className="num shrink-0">+{r.work.length - 1}</span>}
            </>
          ) : <span>现在没人在改</span>}
        </div>
      </div>
      <div className="col-span-2 flex flex-wrap items-center gap-2 lg:col-span-1 lg:justify-end">
        <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[12px] whitespace-nowrap ${TONE[r.tone ?? "muted"]}`}>
          {r.tone === "ok" && <span aria-hidden>✓</span>}{r.chip}
        </span>
        <span className="flex gap-1.5">
          {!r.manual && <a className="btn" href={latestRun?.url ?? `${r.url}/actions`} target="_blank" rel="noreferrer">流水线 ↗</a>}
          {r.argo && <a className="btn" href={r.argo.url} target="_blank" rel="noreferrer">Argo ↗</a>}
        </span>
      </div>
    </div>
  );
}

// Ambient contribution graph over the last year (topic "contrib"), above the pipeline.
function Contributions() {
  const d = useFinanceTopic<ContribTopic>("contrib");
  if (!d?.ok || !Array.isArray(d.days)) return <Card id="code-contrib" label="git // contributions"><Pending topic={d} /></Card>;
  const s = contribStats(d);
  const tiles = [
    { k: "一年提交", v: s.total, unit: "次" },
    { k: "活跃天数", v: s.active, unit: "天" },
    { k: "当前连续", v: s.current, unit: "天" },
    { k: "最长连续", v: s.longest, unit: "天" },
  ];
  return (
    <Card id="code-contrib" label="git // contributions"
      aside={<span className="text-[11px] text-faint">{d.stale ? "数据过期 · " : ""}不含 CI 部署提交 · {d.tz.split("/").pop()?.replace("_", " ")} 时间</span>}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {tiles.map((t) => (
          <div key={t.k} className="inner px-3 py-2.5">
            <div className="text-[11.5px] text-muted">{t.k}</div>
            <div className="mt-0.5 flex items-baseline gap-1"><span className="num glow text-[22px] font-semibold text-ink">{t.v}</span><span className="text-[11px] text-faint">{t.unit}</span></div>
          </div>
        ))}
        <div className="inner col-span-2 px-3 py-2.5 sm:col-span-1">
          <div className="text-[11.5px] text-muted">最忙的一天</div>
          <div className="mt-0.5 flex items-baseline gap-1.5">
            <span className="num glow text-[22px] font-semibold text-violet">{s.busiest?.n ?? 0}</span>
            <span className="truncate text-[11px] text-faint">{s.busiest?.label ?? "—"}</span>
          </div>
        </div>
      </div>
      <ContribGraph d={d} />
      <div className="-mx-5 mt-1 grid grid-cols-[minmax(0,1fr)] gap-4 border-t border-line px-5 pt-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="min-w-0">
          <div className="mb-2 text-[11.5px] text-muted">近 30 天 · 几点写代码</div>
          <ContribHours hours={d.hours} />
        </div>
        <div className="min-w-0">
          <div className="mb-2 text-[11.5px] text-muted">一年里各仓库的份额</div>
          <div className="flex h-2.5 overflow-hidden rounded-full bg-white/[0.04]">
            {s.perRepo.map((r) => <span key={r.id} style={{ width: `${(r.n / Math.max(1, s.total)) * 100}%`, background: color(r.id), boxShadow: `0 0 10px ${color(r.id)}` }} />)}
          </div>
          <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1.5 text-[12px] text-muted">
            {s.perRepo.map((r) => (
              <span key={r.id} className="flex items-center gap-1.5">
                <i className="inline-block h-2 w-2 rounded-full" style={{ background: color(r.id) }} />
                {r.label}<span className="num font-semibold text-ink">{r.n}</span>
              </span>
            ))}
          </div>
        </div>
      </div>
    </Card>
  );
}

export default function Code({ tab }: { tab: string }) {
  return tab === "contributions" ? <Contributions /> : <Pipeline />;
}

function Pipeline() {
  const d = useFinanceTopic<CodeTopic>("code");
  const [days, setDays] = useState<Days>("14");
  const [mode, setMode] = useState<Mode>("repo");
  const now = Date.now() / 1000;
  const W = Number(days) * 86400;
  const { cur, prev } = useMemo(() => {
    const t = Date.now() / 1000;
    const all = (d?.repos ?? []).flatMap((repo) => repo.commits.map((c) => ({ repo, c })));
    return {
      cur: all.filter(({ c }) => (c.at ?? 0) >= t - W),
      prev: all.filter(({ c }) => (c.at ?? 0) >= t - 2 * W && (c.at ?? 0) < t - W),
    };
  }, [d, W]);
  if (!d?.ok || !Array.isArray(d.repos)) return <Card id="code" label="code // pipeline"><Pending topic={d} /></Card>;
  const repos = d.repos;
  const sum = summaryLine(repos, now);
  return (
    <div className="rise grid grid-cols-[minmax(0,1fr)] gap-4">
      <Card id="code" label={`code // ${repos.length} repos`}>
        {/* Title row */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 items-center gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-violet/15 text-violet"><IconCode size={19} /></span>
            <div className="min-w-0">
              <div className="truncate text-[16px] font-semibold text-ink">代码流水线</div>
              <div className="truncate text-[12px] text-faint">
                {repos.length} 个仓库 · {cur.length} 次提交 · {days} 天{d.stale ? " · 数据过期" : ""}{d.argo_error ? ` · ${d.argo_error}` : ""}
              </div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Segmented id="code-days" value={days} onChange={setDays}
              options={[{ value: "7", label: "7 天" }, { value: "14", label: "14 天" }, { value: "30", label: "30 天" }]} />
            <Segmented id="code-mode" value={mode} onChange={setMode}
              options={[{ value: "stage", label: "按阶段" }, { value: "repo", label: "按仓库" }]} />
          </div>
        </div>

        <div className="-mx-5 mt-2 border-t border-line px-5 pt-5"><Headline repos={repos} cur={cur} prev={prev} /></div>

        <div className="-mx-5 mt-2 border-t border-line px-5 pt-4">
          <Funnel repos={repos} commits={cur} mode={mode} />
          <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1.5 text-[12px] text-muted">
            {repos.map((r) => (
              <span key={r.id} className="flex items-center gap-1.5">
                <i className="inline-block h-2 w-2 rounded-full" style={{ background: color(r.id) }} />
                {r.label}<span className="num font-semibold text-ink">{cur.filter((x) => x.repo.id === r.id).length}</span>
              </span>
            ))}
          </div>
        </div>

        <div className="-mx-5 mt-2 border-t border-line px-5 pt-4">
          <div className="flex items-start justify-between gap-3">
            <p className="flex min-w-0 items-start gap-2 text-[13.5px] text-ink">
              <span aria-hidden className={sum.tone === "error" ? "text-red" : sum.tone === "warn" ? "text-amber" : "text-green"}>✦</span>
              <span>{sum.text}。</span>
            </p>
            <span className="hidden shrink-0 text-[11px] text-faint sm:inline">规则生成 · 只读</span>
          </div>
          <div tabIndex={0} role="region" aria-label="仓库流水线" className="scroll-thin mt-1 max-h-56 overflow-y-auto">{repos.map((r) => <RepoRow key={r.id} r={r} now={now} />)}</div>
        </div>

        <div className="-mx-5 -mb-5 flex flex-col gap-3 rounded-b-[10px] border-t border-line bg-white/[0.02] px-5 py-3.5 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-[11.5px] text-faint">只读 · Forgejo 和 Argo CD · 每 30–60 秒刷新</p>
          <div className="flex gap-2">
            <a className="btn" href="https://git.dev.example.com/yimin12" target="_blank" rel="noreferrer">Forgejo ↗</a>
            <a className="btn" href="https://argocd.dev.example.com/applications" target="_blank" rel="noreferrer">Argo CD ↗</a>
          </div>
        </div>
      </Card>
    </div>
  );
}
