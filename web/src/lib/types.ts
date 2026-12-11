export type AppStatus = { up: boolean; ms: number | null; code: number | null; history: (number | null)[] };
export type App = {
  id: string; name: string; group: string; title: string; desc: string;
  href: string; ping: string | null; icon: string; status: AppStatus | null;
  // "group": shown only to the admins group (a tile for a group page such as AI 漫剧).
  audience?: "group";
};
export type Group = { id: string; name: string; color: string };
export type AppsTopic = { ok: boolean; at: number; checked: number; up: number; groups: Group[]; apps: App[] };

type Hourly = { time: string[]; temperature_2m: number[]; precipitation_probability: number[]; weather_code: number[] };
type Daily = {
  time: string[]; weather_code: number[]; temperature_2m_max: number[]; temperature_2m_min: number[];
  sunrise: string[]; sunset: string[]; uv_index_max: number[]; precipitation_probability_max: number[];
};
export type City = { name: string; tz: string; current: { temperature_2m: number; weather_code: number }; daily: Daily };
export type MeTopic = {
  ok: boolean; at: number;
  home: {
    name: string; lat: number; lon: number; tz: string;
    current: { temperature_2m: number; apparent_temperature: number; relative_humidity_2m: number; weather_code: number;
      wind_speed_10m: number; is_day: number; precipitation: number };
    hourly: Hourly; daily: Daily;
  };
  aqi: { us_aqi: number; pm2_5: number } | null;
  cities: City[];
};

// Key information an app shows on its card (topic "appinfo", built by backend/integrations.py).
export type AppInfo = {
  metrics?: { label: string; value: number | string; unit?: string; tone?: "ok" | "warn" | "bad" }[];
  items?: { title: string; sub?: string; right?: string }[];
  bar?: { value: number; label: string };
  spark?: number[];
  error?: string;
  extra?: Record<string, number>;
};
export type AppInfoTopic = { ok: boolean; at: number; apps: Record<string, AppInfo> };

// ---- ai page types ----
export type AiNode = { name: string; up: boolean; last_ok: number; today: number; week: number; days30: number; month: number; total: number; tokens30: number };
export type AiSum = { today: number; week: number; days30: number; month: number; total: number; tokens30: number };
export type AiCounts = { prompts?: number; tool_calls?: number; claude_sessions?: number; codex_sessions?: number; subagents?: number };
export type AiLimitWindow = { used: number; resets: number; reset_passed: boolean };
export type AiTopic = {
  ok: boolean; at: number; today: string; day_start: number; collected: number;
  nodes: AiNode[]; sum: AiSum;
  daily: { day: string; by_node: Record<string, number> }[];
  models: { model: string; tool: string; usd: number; tokens: number }[];
  unpriced: string[];
  activity: { today: AiCounts; week: AiCounts };
  projects: { project: string; usd: number; nodes: string[] }[];
  limits: { tool: string; at: number; node: string; windows: Record<string, AiLimitWindow> }[];
  orca: { node: string; tasks: Record<string, number>; agents: number; prs: number; seconds: number; runs: number }[];
};
export type CicdTopic = {
  ok: boolean; at: number; repo: string;
  apps: { name: string; sync: string; health: string; revision: string; phase: string; finished: string; history: { revision: string; at: string }[] }[];
  runs: { id: number; sha: string; title: string; status: string; conclusion: string | null; started: string; updated: string; url: string }[];
  jobs: { name: string; status: string; conclusion: string | null; started: string; completed: string | null }[];
};
export type StarRepo = { name: string; url: string; language?: string; description?: string; stars: number; delta: number; score: number; days: number; spike: boolean; daily: number[] };
export type StarsTopic = { ok: boolean; at: number; github: StarRepo[]; gitlab: StarRepo[]; window: number };

// ---- infra page types ----
export type Err = { error?: string; ok?: boolean; stale?: boolean };
export type PveNode = { name: string; status: string; cpu: number; mem: number; maxmem: number; maxcpu?: number; disk: number;
  maxdisk: number; uptime: number; history: { cpu: (number | null)[]; mem: (number | null)[]; net: (number | null)[] } };
export type PveGuest = { vmid: number; name: string; type: "VM" | "LXC"; node: string; status: string; cpu: number; maxcpu?: number;
  mem: number; maxmem: number; disk: number; maxdisk: number; uptime: number };
export type PveStorage = { name: string; type?: string; shared: boolean; content: string; used: number; total: number; free: number;
  status?: string; nodes: string[] };
export type PbsData = Err & { stores?: { name: string; total: number; used: number; free: number; full_at?: number }[];
  groups?: { id: string; comment: string; count: number; last?: number; size?: number; store: string }[];
  tasks?: { type: string; id: string; start: number; end?: number; status: string }[] };
export type PveTopic = { ok: boolean; cluster: Err & { nodes?: PveNode[]; guests?: PveGuest[]; storages?: PveStorage[] }; pbs: PbsData };
export type NasTopic = Err & {
  now?: number; version?: string; uptime?: number; model?: string;
  pool?: { name: string; status: string; healthy: boolean; used: number; free: number; layout: string; scrub?: number | null };
  disks?: { label: string; size: number; status: string; errors: number }[];
  datasets?: { name: string; used: number }[];
  mem?: { total: number; available: number; arc: number };
  alerts?: { level: string; text: string }[];
  live?: { t: number[]; cpu: (number | null)[]; down: (number | null)[]; up: (number | null)[] };
  week?: { t: number[]; cpu: (number | null)[]; disk: (number | null)[]; net: (number | null)[] };
  lanes?: { t: number[]; step: number; disks: Record<string, (number | null)[]> };
};
export type StorageTopic = Err & {
  pvcs?: { ns: string; name: string; class: string; node?: string; total: number; used: number | null; free: number | null; shared: boolean }[];
  nodes?: { name: string; total: number; free: number; used: number }[];
};
export type DnsDetail = Err & { name: string; queries: number; blocked: number; avg_ms: number; units?: string; series: number[];
  blocked_series: number[]; top_blocked: { name: string; count: number }[]; top_clients: { name: string; count: number }[] };
export type HealthTopic = Err & {
  disks: Err & { items?: { name: string; model: string; host?: string; size: number; type: string; temp?: number; hours?: number; status: number }[] };
  dns: DnsDetail[];
  kuma: Err & { monitors?: { name: string; type: string; up: boolean | null; ms: number | null; cert_days: number | null }[] };
};
export type ClusterTopic = Err & { nodes?: { name: string; cpu: number; mem: number; history: number[] }[];
  pods?: { ns: string; pod: string; node?: string; cpu: number; mem: number }[] };
export type RadarTopic = Err & { components?: { name: string; running: string; latest: string; behind: boolean; repo: string }[] };

// ---- media cards ----
// Extra numbers some integrations add for the dedicated home cards (jellyfin, immich, paperless).
export type AppInfoExtra = Record<string, number>;

// ---- agents page types ----
export type AgentState = "progress" | "waiting" | "ready" | "blocked" | "failed" | "dropped";
export type AgentTask = {
  id: number; title: string; status: string; state: AgentState; attention: string | null; summary: string | null;
  model: string; step: number; ts: number; updated: number; origin_thread: string | null;
  kind?: "task" | "speculative"; pr_url?: string | null; issue_url?: string | null;
};
export type AgentExecJob = {
  id: number; ts: number; executor: string; capability: string; task_id: number | null; status: string;
  attempts: number; claimed_ts: number | null; finished_ts: number | null; exit_status: number | null;
  error: string | null; summary: string; paths: string[];
};
export type AgentExecutor = { name: string; last_seen: number | null; version: string | null; capabilities: string[]; online: boolean; queued: number };
export type AgentIssue = { repo: string; number: number; title: string; url: string; decision: string; mode: string; ts: number; task_id?: number };
export type AgentMessage = { id: number; ts: number; sender: string; thread: string; text: string; task_id: number | null };
export type AgentsTopic = {
  ok: boolean; error?: string; at: number; tasks: AgentTask[]; outbox: AgentMessage[];
  router_error: string | null; counts: Record<AgentState, number>;
  executors?: AgentExecutor[]; exec_jobs?: AgentExecJob[];
  speculative?: { mode: string; repos: string[]; issues: AgentIssue[] };
};
export type AgentTaskDetail = AgentTask & {
  spec: string; has_report: boolean; steps: { ts: number; actor: string; step: string; note: string }[];
  exec_jobs?: AgentExecJob[];
};

// Topic "ailive": which agent sessions are mid-task on each machine (pve01 polls them every minute).
export type AiLiveState = "running" | "background" | "idle" | "unknown" | "offline";
export type AiLiveSession = { tool: string; id: string; project: string; title: string; state: "running" | "background" | "idle"; last: number };
export type AiLiveNode = { node: string; up: boolean; polled: number; state: AiLiveState; running: number; background: number; idle: number; last: number; sessions: AiLiveSession[] };
export type AiLiveTopic = { ok: boolean; at: number; stale?: boolean; error?: string; nodes: AiLiveNode[]; running: number; background: number; busy_nodes: number };

// Topic "resources" (backend/resources.py): every machine, physical hosts with their VMs/LXCs.
export type ResGpu = { model: string; util: number; mem_used?: number | null; mem_total?: number | null; temp?: number | null; power?: number | null };
export type ResMachine = {
  name: string; kind: "physical" | "vm" | "lxc"; parent: string | null; roaming: boolean; os: string;
  state: "online" | "offline" | "unknown"; source: "prometheus" | "proxmox";
  cpu: number | null; cores: number | null; mem_used: number | null; mem_total: number | null;
  disk_used: number | null; disk_total: number | null; rx: number | null; tx: number | null; uptime: number | null;
  gpus: ResGpu[]; spark: { cpu: (number | null)[]; mem: (number | null)[] };
};
export type ResourcesTopic = { ok: boolean; at: number; stale?: boolean; machines: ResMachine[];
  summary: { online: number; total: number; cores: number; mem_used: number; mem_total: number; gpus: number } };
// Topic "power" (backend/power.py): modelled watts per physical machine, kWh by local day, saving tips.
export type PowerMachine = { name: string; state: "online" | "offline"; note: string; cpu: number | null; est_w: number; gpu_w: number; w: number };
export type PowerTip = { machine: string; kind: "gpu" | "governor" | "idle"; save_kwh_year: number | null; text: string };
export type PowerTopic = {
  ok: boolean; at: number; stale?: boolean; error?: string;
  now: { w: number; machines: PowerMachine[] };
  kwh: { today: number; d7: number; d30: number; by_machine_30d: Record<string, number> };
  days: { date: string; kwh: number; by: Record<string, number> }[];
  tips: PowerTip[];
  // POWER_TARIFF (power.tariff): per_kwh is the marginal price; source "bill" = backed out of the bill's kWh,
  // "tariff" = the published rates (then the bill's kWh is the estimate). expired: past the supply price's end.
  price: {
    per_kwh: number; fixed: number; currency: string; note: string; source: "bill" | "tariff"; until: string | null; expired: boolean;
    bill: { start: string; end: string; days: number; amount: number; kwh: number | null; kwh_estimated: boolean; avg_per_kwh?: number } | null;
  } | null;
  // From the last 7 whole days; bill_share: the homelab's share of the bill's kWh (over the days still in Prometheus).
  estimate: { day_kwh: number; month_kwh: number; month_cost: number; bill_share: number | null; bill_days_covered: number } | null;
};
export type HostDetail = {
  ok: boolean; name: string; kind: string; parent: string | null;
  week: { cpu: (number | null)[]; mem: (number | null)[]; net: (number | null)[] };
  disks: { mount: string; used: number; total: number }[];
  nics: { name: string; rx: number; tx: number }[];
  temps: { name: string; c: number }[];
  processes: { name: string; cpu: number; rss?: number | null }[];
  gpus: ResGpu[];
  guests: { name: string; type: string; status: string; cpu: number; mem: number; maxmem: number }[];
  pods: { namespace: string; pod: string; cpu: number }[];
  ai: AiLiveSession[];
};

// 文件 page (backend/filehub.py through /api/files/*).
export type FileStorage = { id: string; label: string; group: string; type: "local" | "sftp"; kind: "data" | "app" | "host";
  readonly: boolean; online?: boolean | null; total?: number; free?: number };
export type FileEntry = { name: string; dir: boolean; size: number; mtime: number };
export type FileRef = { s: string; p: string };
export type FileJob = { id: number; created: number; user: string; op: "copy" | "move";
  state: "queued" | "running" | "done" | "failed" | "cancelled"; phase: string | null; error: string | null;
  bytes: number; total: number; speed?: number | null; eta?: number | null; current?: string | null; left_out?: number | null; left_out_min?: number | boolean | null;
  started?: number | null; finished?: number | null; spec: { src: FileRef; dst: FileRef; dir: boolean; overwrite: boolean } };
export type FileAudit = { id: number; at: number; user: string; action: string; storage: string; path: string;
  dst_storage: string | null; dst_path: string | null; result: string; detail: string | null };

// Topic "cards" (backend/cards.py): this month's credit-card benefits from Financial Brain.
export type CardUsage = { id: string; used_on: string; amount: number; note: string };
// A statement credit (or reversal) Financial Brain matched to a benefit; amount > 0 is money back.
export type CardPosting = { id: string; kind: string; description: string; amount: number; transaction_date: string | null;
  posted_date: string | null; match_status: string };
// used_manual / used_auto: recorded by hand / matched from statements (null from an older Financial Brain).
export type CardBenefit = { id: string; name: string; cycle: string; note: string; amount: number; used: number; remaining: number;
  used_manual: number | null; used_auto: number | null; over_amount: boolean; postings: CardPosting[];
  period_start: string | null; period_end: string | null; days_left: number | null; usages: CardUsage[] };
export type CreditCard = { id: string; issuer: string; name: string; benefits: CardBenefit[]; remaining: number; amount: number;
  annual_fee: number | null; last_fee_posted_on: string | null };
// pending: statement credits waiting for review in Financial Brain (this month's topic only; null = unknown).
export type CardsTopic = { ok: boolean; at: number; stale?: boolean; month: string; today: string; pending?: number | null;
  totals: { amount: number; used: number; remaining: number }; cards: CreditCard[];
  expiring: (CardBenefit & { card: string; issuer: string })[] };

// 信用卡 page 消费提醒 (GET /api/cards/spend-alerts, backend/cards.py load_spend_alerts): Financial
// Brain's spend alerts. enabled: false when Financial Brain does not have the feature yet. Money in cents.
export type SpendAlertKind = "subscription" | "fee" | "anomaly" | "wrong_card";
export type SpendAlert = { id: string; kind: SpendAlertKind; rule: string; severity: "low" | "medium" | "high"; status: string;
  merchant: string | null; occurred_on: string | null; amount: number; monthly_savings: number; one_time: number; explanation: string;
  card_name: string | null; card_linked: boolean; account_name: string | null; account_mask: string | null };
export type SpendAlerts = { ok: true; enabled: false } | { ok: true; enabled: true; monthly_savings: number; one_time: number;
  open: Record<SpendAlertKind, number>; open_total: number; last_synced_at: string | null; alerts: SpendAlert[] };

// Topic "stocks" (backend/stocks.py): the Financial Brain stock portfolio, read only, fetched every 5 minutes.
// Money in cents; null = not reported (shown as "—", never 0). Holdings and totals carry Financial Brain's
// quoted figures when quotes.status is live or closed; accounts are always as stated by each broker.
export type StockOption = { underlying: string; expiry: string; type: "call" | "put"; strike: number };
export type StockHolding = { symbol: string; description: string; class: "security" | "option"; option: StockOption | null;
  quantity: number | null; price: number | null; value: number; cost_basis: number | null; unrealized: number | null;
  day_change: number | null; weight: number; brokers: string[];
  // quoted: priced from a market quote (false = the statement price). price_time: when that quote was made.
  quoted: boolean; price_time: string | null; underlying_price: number | null };
export type StockAccountHolding = { symbol: string; description: string; class: "security" | "option" | "cash";
  option: StockOption | null; quantity: number | null; price: number | null; value: number; cost_basis: number | null;
  unrealized: number | null; day_change: number | null };
// key: broker + crypto-or-not + last 4 of the number (one account, one entry). reported: the broker's own total
// for the account, null when it reports none. holdings: every position, cash included; they add up to value.
export type StockAccount = { broker: string; label: string; key: string; source: string; as_of: string | null;
  value: number; cash: number; reported: number | null; positions: number; warnings: string[];
  holdings: StockAccountHolding[] };
export type StockSync = { provider: string; status: string; message: string | null; checked_at: string | null; credential_expires_on: string | null;
  // Minutes since broker-sync last reported this provider, once three of its intervals have passed; else null.
  // Missing on a cache from an older build.
  late_minutes?: number | null };
// GET /api/brokers/status (backend/brokers.py, from broker-sync's login port): what can be logged in to again.
export type BrokerLoginStatus = {
  snaptrade: { configured: boolean; connections?: { broker: string; disabled: boolean }[]; error?: string };
  robinhood: { logged_in: boolean; refresh_token: boolean; mode: "redirect" | "paste" };
  ibkr_flex: { configured: boolean; expires_on: string | null };
};
export type StocksTopic = { ok: boolean; at: number; stale?: boolean; error?: string;
  totals: { value: number; cash: number; cost_basis: number | null; unrealized: number | null; day_change: number | null;
    missing_cost: number; missing_day_change: number;
    // Cash held and margin borrowed apart; null unless they add back to `cash` exactly.
    cash_split: { held: number; borrowed: number } | null;
    // statement_value: the statements' own total, which accounts_sum is checked against (value is quoted).
    accounts_sum: number; statement_value: number };
  accounts: StockAccount[]; holdings: StockHolding[]; sync: StockSync[];
  // live: regular hours; closed: the last session's prices; unconfigured / unavailable: statement prices only;
  // unreachable: Financial Brain's quotes could not be read at all. Missing on a cache from an older build.
  quotes?: { status: "live" | "closed" | "unconfigured" | "unavailable" | "unreachable"; message?: string | null;
    checked_at?: string | null; session?: string | null; not_quoted?: number };
  // Today's net value, [epoch seconds, cents], one point per 5 minutes; null when it could not be read.
  intraday?: { session: string | null; previous_close: number | null; points: [number, number][] } | null;
  // Each held stock's prices through its last session, oldest first; null when they could not be read.
  sparklines?: { session: string | null; series: Record<string, number[]> } | null;
  failed?: string[]; every?: number };

// Topic "code" (backend/repos.py): the deploying repositories and every recent commit's stages.
export type CodeStageState = "done" | "skipped" | "running" | "waiting" | "failed" | "cancelled" | "unknown" | "na" | null;
export type CodeStageName = "commit" | "check" | "image" | "scan" | "deploy" | "live";
export type CodeCommit = {
  sha: string; title: string; author: string; at: number | null; pushed: number | null; run: number | null;
  legacy: boolean; recovered?: boolean; stuck: CodeStageName | null; current: CodeStageName | null;
  stages: [CodeStageState, number | null, number | null][]; // [state, start, end] in STAGES order
};
export type CodeRun = { n: number; status: "done" | "failed" | "cancelled" | "running"; title: string; sha: string; at: number | null; end: number | null; url: string; event: string };
export type CodeWorker = { kind: string; title: string; node?: string; state: string; id?: number; last?: number };
export type CodeRepo = {
  id: string; label: string; desc: string; manual: boolean; url: string; branch?: string; error?: string; argo_error?: string;
  commits: CodeCommit[]; runs: CodeRun[]; ci_since?: number | null; fails_7d?: number;
  prs: { open: number; oldest?: number | null; items: { n: number; title: string; at: number | null; author: string; url: string; draft: boolean }[] };
  argo: { name: string; sync: string; health: string; phase: string; url: string } | null;
  work: CodeWorker[]; chip?: string; tone?: "ok" | "busy" | "warn" | "error" | "muted";
};
export type CodeTopic = { ok: boolean; error?: string; at: number; stale?: boolean; now: number; repos: CodeRepo[]; argo_error?: string | null };
export type CodeSumTopic = {
  ok: boolean; error?: string; at: number; stale?: boolean; moving: number; stuck: number; failing?: number;
  last: { at: number; repo: string; title: string; sha: string } | null;
  repos: { id: string; label: string; chip: string; tone: CodeRepo["tone"] }[];
};

// ---- AI 漫剧 page types (backend/manju.py, collectors/manju/collect.py) ----
export type ManjuStageState = "done" | "running" | "partial" | "pending";
export type ManjuStage = { key: string; label: string; done: number; total: number; state: ManjuStageState; updated: number; note: string };
export type ManjuShot = {
  id: string; size?: string; gen?: string; face: boolean; scene?: string; chars: string[]; speaker?: string; listener?: string;
  micro?: string; lcut?: string; gap?: string; board_prompt?: string; motion?: string; cont?: Record<string, unknown> | null;
  plan_s?: number; lines: string[]; tl: { start?: number; dur?: number } | null;
  plate: boolean; audio: boolean | null; shot_audio: boolean | null;
  boards: number; board_gate: boolean | null; board_score: Record<string, number> | null; board_tries: number;
  video: { file: string; size: number; mtime: number; n: number } | null;
};
export type ManjuJob = {
  t: number; kind: string; tag: string; status: string; shot: string; wall_s?: number | null; exec_s?: number | null;
  vram_min_free_gb?: number | null; gate?: boolean | null; gate_note?: string | null; size_ok?: boolean | null; frames_ok?: boolean | null;
  model?: string; seed?: number | null; cand?: number | null; score?: Record<string, number> | null;
};
export type ManjuLine = { id: string; who: string; kind: string; text: string; emo: string; note?: string; picked: boolean; cands: number };
export type ManjuProc = { pid: number; script: string; sub: string; started: number };
export type ManjuRound = {
  id: string; title: string; w?: number; h?: number; fps?: number; end_card?: string[]; space?: Record<string, string> | null;
  chars: { name: string; outfit?: string; id_mark?: string; expr: string[] }[];
  lines: ManjuLine[]; stages: ManjuStage[]; shots: ManjuShot[]; jobs: ManjuJob[];
  stats: { jobs: number; ok: number; failed: number; gpu_s: number; gate_pass: number; gate_total: number; first: number; last: number;
    by_kind: Record<string, { n: number; fail: number; exec_s: number }> };
  procs: ManjuProc[]; logs: { name: string; mtime: number; tail: string[] }[];
};
export type ManjuTopic = {
  ok: boolean; error?: string; stale?: boolean;
  collector: { ok: boolean; age: number; host?: string; ms?: number; generated?: number; error?: string };
  comfy?: { ok: boolean; running?: number; pending?: number; gpu?: string; vram_total_gb?: number; vram_free_gb?: number; version?: string; error?: string };
  procs?: ManjuProc[];
  series?: { title: string; episodes: { code: string; name: string; size: number; mtime: number; srt: boolean }[] }[];
  rounds?: { id: string; title: string; shots: number; detail: boolean; updated: number }[];
  current?: ManjuRound | null;
};

// Topic "contrib" (backend/contrib.py): commits per local day over the last 53 weeks, all deploying repositories.
export type ContribDay = { d: string; n: number; r: Record<string, number> };
export type ContribTopic = { ok: boolean; at: number; stale?: boolean; error?: string; tz: string; start: string; today: string;
  days: ContribDay[]; hours: number[]; errors?: string[]; repos: { id: string; label: string }[] };

// GET /api/cards/spend-advice (backend/cards.py): Financial Brain's monthly spending advice (mch-brain
// docs/spend-advice.md), written by homelab-agents with Claude. Money in cents. The report is null until
// the first one is written; months/categories/coverage are live from the stored transactions.
export type SpendAdviceCategory = "dining" | "groceries" | "shopping" | "travel" | "transport" | "housing_utilities" | "services"
  | "health" | "entertainment" | "personal_care" | "education" | "gifts_donations" | "government" | "home" | "other";
export type SpendAdviceCut = { title: string; merchant: string | null; category: SpendAdviceCategory;
  action: "cancel" | "reduce" | "replace" | "avoid_fee" | "negotiate" | "switch_card"; current_monthly_cents: number;
  monthly_savings_cents: number; confidence: "high" | "medium" | "low"; reason: string; how: string };
export type SpendAdviceReport = { summary: string; current_monthly_cents: number; target_monthly_cents: number; cuts: SpendAdviceCut[];
  budgets: { category: SpendAdviceCategory; current_monthly_cents: number; target_monthly_cents: number; note: string }[];
  observations: string[]; questions: string[] };
export type SpendAdvice = { ok: true; enabled: false } | { ok: true; enabled: true; report: SpendAdviceReport | null;
  generated_at: string | null; model: string | null; period_from: string | null; period_to: string | null;
  months: { month: string; spend_cents: number }[];
  categories: { category: SpendAdviceCategory; last12_monthly_cents: number; prev12_monthly_cents: number }[];
  coverage: { from: string | null; to: string | null; months: number;
    cards: { card: string; plaid_from: string | null; statement_from: string | null; to: string | null; purchases: number }[] } };
