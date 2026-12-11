// Admin mode: the financial pages (信用卡, 股票 and the Financial Brain summary on 首页) stay hidden until
// an admin unlocks them with a passkey or the admin password (backend/app.py admin_unlock). The unlock is an
// HttpOnly cookie the server checks on every financial request, so hiding here is only the view:
// the data itself never reaches a locked browser. ADMIN_GATE=off on the server skips the password.
import { useSyncExternalStore } from "react";
import { forgetTopic, useTopic } from "./stream";

// known: false until the server has answered once (pages wait instead of flashing the lock).
export type AdminState = { gate: boolean; eligible: boolean; unlocked: boolean; until: number | null; configured: boolean; known?: boolean };

const FINANCE_TOPICS = ["cards", "stocks", "code_admin", "codesum_admin", "contrib_admin"];
let state: AdminState = { gate: true, eligible: false, unlocked: false, until: null, configured: true };
let loaded = false;
let inflight: Promise<void> | null = null;
const SIGNAL = "admin-signal"; // localStorage key: other tabs re-check when it changes
let timer = 0;
const listeners = new Set<() => void>();

function set(next: AdminState) {
  state = { ...next, known: true };
  loaded = true;
  window.clearTimeout(timer);
  // The cookie runs out on its own: lock the view at the same moment.
  if (next.unlocked && next.until) {
    const ms = next.until * 1000 - Date.now();
    timer = window.setTimeout(() => set({ ...state, unlocked: false, until: null }), Math.max(0, Math.min(ms, 2 ** 31 - 1)));
  }
  // Locked: no financial data may stay in memory or in the topic cache.
  // (Also on the first answer: a browser from before admin mode may still have them cached.)
  if (!next.unlocked) FINANCE_TOPICS.forEach(forgetTopic);
  listeners.forEach((l) => l());
}

export function refreshAdmin(): Promise<void> {
  inflight ??= fetch("/api/admin")
    .then((r) => (r.ok ? r.json() : null))
    .then((s: AdminState | null) => void (s && set(s)))
    .catch(() => undefined)
    .finally(() => (inflight = null));
  return inflight;
}

function signal() {
  try {
    localStorage.setItem(SIGNAL, String(Date.now()));
  } catch {
    /* storage unavailable: other tabs catch up on focus */
  }
}

// Another tab locked or unlocked, or this tab comes back: ask the server again.
if (typeof window !== "undefined") {
  window.addEventListener("storage", (e) => e.key === SIGNAL && refreshAdmin());
  window.addEventListener("focus", () => loaded && refreshAdmin());
  document.addEventListener("visibilitychange", () => loaded && document.visibilityState === "visible" && refreshAdmin());
}

function post(path: string, body: unknown) {
  return fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" },
    body: JSON.stringify(body),
  });
}

type Answer = Partial<AdminState> & { ok?: boolean; error?: string; options?: unknown };

async function ask(path: string, body: unknown, failed: string): Promise<{ out?: Answer; error?: string }> {
  try {
    const r = await post(path, body);
    const out = (await r.json().catch(() => ({}))) as Answer;
    return r.ok && out.ok ? { out } : { error: out.error ?? `${failed}（${r.status}）` };
  } catch {
    return { error: "连不上服务器" };
  }
}

async function unlock(path: string, body: unknown): Promise<string | null> {
  const { out, error } = await ask(path, body, "解锁失败");
  if (!out) return error ?? "解锁失败";
  set({ gate: out.gate ?? true, eligible: true, unlocked: true, until: out.until ?? null, configured: true });
  signal();
  return null;
}

// Resolves to an error message, or null once unlocked.
export const unlockAdmin = (password: string) => unlock("/api/admin/unlock", { password });

// Passkeys (backend/passkeys.py). The options are fetched before the click that uses them: Safari only
// opens the passkey sheet straight from a user's action.
// Not in the iPhone app: its WKWebView has no associated domain, so the system refuses passkeys there.
export const passkeySupported = () =>
  !navigator.userAgent.includes("HomelabApp/") &&
  typeof PublicKeyCredential !== "undefined" && "parseRequestOptionsFromJSON" in PublicKeyCredential &&
  "parseCreationOptionsFromJSON" in PublicKeyCredential;

// options null without an error: this user has no passkey yet.
export type PasskeyLookup = { options: PublicKeyCredentialRequestOptionsJSON | null; error?: string };

export async function passkeyOptions(): Promise<PasskeyLookup> {
  const { out, error } = await ask("/api/admin/passkey/options", {}, "读不到 passkey");
  return { options: (out?.options as PublicKeyCredentialRequestOptionsJSON | undefined) ?? null, error };
}

// null once unlocked; "" when the user closed the browser's sheet (nothing to report).
export async function unlockWithPasskey(options: PublicKeyCredentialRequestOptionsJSON, abort: AbortSignal): Promise<string | null> {
  let credential: unknown;
  try {
    const publicKey = PublicKeyCredential.parseRequestOptionsFromJSON(options);
    credential = ((await navigator.credentials.get({ publicKey, signal: abort })) as PublicKeyCredential).toJSON();
  } catch (e) {
    const name = (e as Error).name;
    return name === "NotAllowedError" || name === "AbortError" ? "" : `passkey 用不了（${name}）`;
  }
  return unlock("/api/admin/passkey/unlock", { credential });
}

export async function preparePasskey(password: string): Promise<{ options?: PublicKeyCredentialCreationOptionsJSON; error?: string }> {
  const { out, error } = await ask("/api/admin/passkey/register-options", { password }, "添加失败");
  return out ? { options: out.options as PublicKeyCredentialCreationOptionsJSON } : { error };
}

// null once added. spent: the server has used up the challenge, so a retry needs new options.
export async function addPasskey(
  options: PublicKeyCredentialCreationOptionsJSON, abort: AbortSignal,
): Promise<{ error: string; spent: boolean } | null> {
  let credential: unknown;
  try {
    const publicKey = PublicKeyCredential.parseCreationOptionsFromJSON(options);
    credential = ((await navigator.credentials.create({ publicKey, signal: abort })) as PublicKeyCredential).toJSON();
  } catch (e) {
    const name = (e as Error).name;
    if (name === "InvalidStateError") return { error: "这里已经有 passkey 了", spent: false };
    const cancelled = name === "NotAllowedError" || name === "AbortError";
    return { error: cancelled ? "没有添加（已取消）" : `添加失败（${name}）`, spent: false };
  }
  const { error } = await ask("/api/admin/passkey/register", { credential }, "添加失败");
  return error ? { error, spent: true } : null;
}

// Locks only once the server has cleared the cookie; otherwise a reload would unlock again.
// Resolves to an error message, or null.
export async function lockAdmin(): Promise<string | null> {
  for (let i = 0; i < 3; i++) {
    const ok = await post("/api/admin/lock", {}).then((r) => r.ok).catch(() => false);
    if (ok) {
      set({ ...state, unlocked: false, until: null });
      signal();
      return null;
    }
  }
  return "退出失败，连不上服务器";
}

const sub = (l: () => void) => {
  listeners.add(l);
  if (!loaded) refreshAdmin();
  return () => listeners.delete(l);
};
export function useAdmin(): AdminState {
  return useSyncExternalStore(sub, () => state);
}

// Tells the admin dialog to open (the lock button in the sidebar, the locked page, the palette).
export const ADMIN_EVENT = "admin-unlock";
export const showAdminUnlock = () => window.dispatchEvent(new Event(ADMIN_EVENT));

// A topic with a public form and an admin twin (backend app.py: code, codesum, contrib). The public form
// leaves the finance repositories out; admin mode reads "<name>_admin", which has them.
export function useFinanceTopic<T>(name: string): T | undefined {
  const unlocked = useAdmin().unlocked;
  return useTopic<T>(unlocked ? `${name}_admin` : name);
}
