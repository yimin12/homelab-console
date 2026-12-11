// 巡检: the homelab doctor (homelab-agents agents/doctor.py) through the agents hub (backend app.py /api/doctor,
// admins only). The last run, open incidents with their diagnosis and what was done, the actions waiting for
// approval (批准 / 拒绝, admin mode, bound to the action's hash) and what was resolved in the last 7 days.
// Polled every 30 seconds and right after a decision; Slack #agents has the same incidents as threads.
import { useCallback, useEffect, useState } from "react";
import { Card } from "../../components/Card";
import { showAdminUnlock, useAdmin } from "../../lib/admin";
import { ago, C, Dot, Kpi, Problem } from "./kit";

type Target = { ns: string; kind: string; name: string };
type Action = { ts: number; label: string; ok: boolean; skipped?: boolean; forbidden?: boolean; result: string };
export type DoctorIncident = {
  id: number; fp: string; check: string; severity: "warning" | "critical"; target: Target; summary: string;
  status: "open" | "fixing" | "awaiting_approval" | "needs_human" | "resolved";
  opened: number; updated: number; resolved: number | null; reopened: number; muted_until: number | null;
  diagnosis: { text: string; confidence: number } | null; diagnosis_error: string | null;
  manual_steps: string[]; notes: string[]; actions: Action[];
};
export type DoctorApproval = {
  id: number; incident_id: number; seq: number; label: string; hash: string; created: number; expires: number;
  incident: { summary: string; severity: string; target: Target };
};
export type DoctorView = {
  ok: boolean; error?: string; now?: number;
  last_run: { started?: number; finished?: number; received?: number; mode?: string; ok?: boolean; findings?: number; actions?: number;
    checks?: Record<string, string>; canary?: string; notes?: string[]; open?: number } | null;
  open: DoctorIncident[]; recent: DoctorIncident[]; approvals: DoctorApproval[];
};

const STATUS: Record<DoctorIncident["status"], [string, string]> = {
  open: ["待处理", C.amber], fixing: ["修复中", C.blue], awaiting_approval: ["等待批准", C.violet],
  needs_human: ["需要人工", C.red], resolved: ["已恢复", C.green],
};

const where = (t: Target) => `${t.ns || "-"} · ${t.kind} ${t.name}`;

function useDoctor() {
  const [data, setData] = useState<DoctorView>();
  const load = useCallback(() => {
    fetch("/api/doctor")
      .then(async (r) => (await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }))) as DoctorView)
      .then((d) => setData(d.ok === false || !d.open ? { ok: false, error: d.error ?? "巡检数据不可用", last_run: null, open: [], recent: [], approvals: [] } : d))
      .catch(() => setData({ ok: false, error: "网络错误", last_run: null, open: [], recent: [], approvals: [] }));
  }, []);
  useEffect(() => {
    load();
    const t = window.setInterval(load, 30_000);
    return () => window.clearInterval(t);
  }, [load]);
  return [data, load] as const;
}

async function decide(a: DoctorApproval, verdict: "approve" | "reject"): Promise<string | null> {
  try {
    const r = await fetch(`/api/doctor/approvals/${a.id}/${verdict}`, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" },
      body: JSON.stringify(verdict === "approve" ? { hash: a.hash } : {}),
    });
    const out = (await r.json().catch(() => ({}))) as { ok?: boolean; error?: string; admin?: boolean };
    if (out.admin) showAdminUnlock();
    return r.ok && out.ok ? null : out.error ?? `失败（${r.status}）`;
  } catch {
    return "连不上服务器";
  }
}

function Sev({ s }: { s: string }) {
  return <Dot ok={s !== "critical"} warn={s === "warning"} />;
}

function StatusChip({ s }: { s: DoctorIncident["status"] }) {
  const [label, color] = STATUS[s] ?? [s, C.amber];
  return <span className="num shrink-0 rounded-full px-2 py-0.5 text-[10px]" style={{ color, background: `color-mix(in oklab, ${color} 16%, transparent)` }}>{label}</span>;
}

function RunCard({ data }: { data?: DoctorView }) {
  const r = data?.last_run;
  const checks = Object.entries(r?.checks ?? {});
  const broken = checks.filter(([, v]) => v !== "ok");
  return (
    <Card id="doctor-run" label="doctor // 上次巡检">
      {!data || !data.ok ? <Problem text={data?.error} topic={data} /> : !r ? <div className="text-[12px] text-muted">还没有巡检记录（每小时 :07 跑一次）</div> : (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Kpi label="时间">{ago(r.finished ?? r.received)}</Kpi>
            <Kpi label="结果" color={r.ok ? C.green : C.amber}>{r.ok ? "一切正常" : `${r.findings ?? 0} 个发现`}</Kpi>
            <Kpi label="未解决" color={data.open.length ? C.red : C.green}>{data.open.length}</Kpi>
            <Kpi label="模式" color={r.mode === "fix" ? C.violet : undefined}>{r.mode === "fix" ? "自动修复" : "只报告"}</Kpi>
          </div>
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted">
            <span>检查 {checks.length - broken.length}/{checks.length} 正常</span>
            <span>本轮动作 {r.actions ?? 0} 个</span>
            {r.canary && r.canary !== "ok" && <span className="text-red">准入 canary 没通过：本轮没有写入</span>}
            {broken.map(([k, v]) => <span key={k} className="text-red" title={v}>{k} 出错</span>)}
          </div>
          {!!r.notes?.length && <ul className="text-[11px] text-faint">{r.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
        </>
      )}
    </Card>
  );
}

function ApprovalsCard({ data, reload }: { data?: DoctorView; reload: () => void }) {
  const admin = useAdmin();
  const [busy, setBusy] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const list = data?.approvals ?? [];
  const act = async (a: DoctorApproval, v: "approve" | "reject") => {
    if (admin.gate && !admin.unlocked) return showAdminUnlock();
    setBusy(a.id);
    setErr(await decide(a, v));
    setBusy(null);
    reload();
  };
  return (
    <Card id="doctor-approvals" label="doctor // 等待批准"
      aside={list.length > 0 && <span className="num text-[11px] text-violet">{list.length} 个动作</span>}>
      {!list.length ? <div className="text-[12px] text-muted">没有等待批准的动作</div> : (
        <div className="flex flex-col gap-2">
          {admin.gate && !admin.unlocked && <div className="text-[11px] text-amber">批准或拒绝要先进入管理员模式</div>}
          {err && <div role="alert" className="text-[11px] text-red">{err}</div>}
          {list.map((a) => (
            <div key={a.id} className="flex items-center gap-3 border-t border-dashed border-line pt-2 text-[12px]">
              <Sev s={a.incident.severity} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-ink"><span className="num mr-1 text-faint">{a.seq}.</span><code>{a.label}</code></div>
                <div className="truncate text-[11px] text-muted" title={a.incident.summary}>{a.incident.summary}</div>
                <div className="num text-[10px] text-faint">{where(a.incident.target)} · {Math.max(0, Math.round((a.expires - Date.now() / 1000) / 3600))} 小时后过期</div>
              </div>
              <button className="btn shrink-0 text-ink" disabled={busy !== null} onClick={() => act(a, "approve")}>批准</button>
              <button className="btn shrink-0 text-faint" disabled={busy !== null} onClick={() => act(a, "reject")}>拒绝</button>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function Incident({ i }: { i: DoctorIncident }) {
  return (
    <div className="flex flex-col gap-1 border-t border-dashed border-line pt-2 text-[12px]">
      <div className="flex items-center gap-2">
        <Sev s={i.severity} />
        <span className="min-w-0 flex-1 truncate text-ink" title={i.summary}>{i.summary}</span>
        <StatusChip s={i.status} />
      </div>
      <div className="num pl-4 text-[10px] text-faint">
        {where(i.target)} · {i.status === "resolved" ? `恢复于 ${ago(i.resolved)}` : `发现于 ${ago(i.opened)}`}
        {i.reopened > 0 && ` · 复发 ${i.reopened} 次`}{i.muted_until && i.muted_until > Date.now() / 1000 ? " · 已忽略 24 小时" : ""}
      </div>
      {i.status !== "resolved" && (
        <div className="flex flex-col gap-1 pl-4 text-[11px]">
          {i.diagnosis ? <div className="text-muted">诊断：{i.diagnosis.text}<span className="num ml-1 text-faint">（把握 {Math.round(i.diagnosis.confidence * 100)}%）</span></div>
            : i.diagnosis_error && <div className="text-faint">没有诊断：{i.diagnosis_error}</div>}
          {i.actions.map((a, k) => (
            <div key={k} className={a.ok ? "text-green" : a.forbidden ? "text-red" : "text-faint"}>
              {a.ok ? "✓" : a.skipped ? "⏭" : "✗"} <code>{a.label}</code> {a.result} <span className="num text-faint">{ago(a.ts)}</span>
            </div>
          ))}
          {!!i.manual_steps.length && (
            <ol className="list-decimal pl-4 text-ink">{i.manual_steps.map((s, k) => <li key={k}>{s}</li>)}</ol>
          )}
          {i.notes.map((n, k) => <div key={k} className="text-faint">{n}</div>)}
        </div>
      )}
    </div>
  );
}

function IncidentsCard({ data, which }: { data?: DoctorView; which: "open" | "recent" }) {
  const list = data?.[which] ?? [];
  const label = which === "open" ? "doctor // 未解决" : "doctor // 近 7 天已恢复";
  return (
    <Card id={`doctor-${which}`} label={label}
      aside={list.length > 0 && <span className={`num text-[11px] ${which === "open" ? "text-red" : "text-green"}`}>{list.length} 个</span>}>
      {!data || !data.ok ? <Problem text={data?.error} topic={data} /> : !list.length ? (
        <div className="text-[12px] text-muted">{which === "open" ? "没有未解决的问题" : "近 7 天没有恢复的问题"}</div>
      ) : (
        <div tabIndex={0} role="region" aria-label={label} className="scroll-thin flex max-h-[36rem] flex-col gap-2 overflow-y-auto">
          {list.map((i) => <Incident key={i.id} i={i} />)}
        </div>
      )}
    </Card>
  );
}

export function DoctorPanel({ col }: { col: string }) {
  const [data, reload] = useDoctor();
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-12">
      <div className={`${col} lg:col-span-5`}>
        <RunCard data={data} />
        <ApprovalsCard data={data} reload={reload} />
      </div>
      <div className={`${col} lg:col-span-7`}>
        <IncidentsCard data={data} which="open" />
        <IncidentsCard data={data} which="recent" />
      </div>
    </div>
  );
}
