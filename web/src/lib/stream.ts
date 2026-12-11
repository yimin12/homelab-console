// One EventSource for the whole app. Components subscribe to topics; the server pushes a topic's
// snapshot at once and again whenever it changes. Native reconnects use the server's retry: 3000.
// A terminal failure (such as HTTP 502) needs a new EventSource after a backoff.
//
// Cache first: every snapshot is also kept in localStorage, so the next page load paints the last
// known data at once and the stream replaces it as live events arrive. The cache is per build (a
// new deploy may change a topic's shape), entries older than a day are dropped, and the cache is
// cleared when a different SSO user signs in.
import { useSyncExternalStore } from "react";
import { checkSession } from "./session";

type Listener = () => void;
const data = new Map<string, unknown>();
const listeners = new Set<Listener>();
const wanted = new Map<string, number>(); // topic -> subscriber count
let source: EventSource | null = null;
let topicsKey = "";
let status: "connecting" | "live" | "offline" = "connecting";
let lastAt = 0; // time of the last event received, for the status line
let retryTimer = 0;
let retryDelay = 1000;
let checkingClosed = false;
let sessionExpired = false;
const MAX_RETRY = 30_000;

declare const __BUILD_ID__: string;
const ROOT = "topic:";
const PREFIX = `topic:${__BUILD_ID__}:`;
const OWNER = "topic-owner";
const MAX_AGE = 24 * 3600 * 1000;
const live = new Set<string>(); // topics that have had a live event since this page loaded
const cachedAt = new Map<string, number>(); // topic -> when its cached snapshot was saved
const unsaved = new Map<string, string>(); // topic -> raw JSON waiting to be written
let saveTimer = 0;

function store(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // blocked storage (private mode, policy)
  }
}

// Remove cache entries: all of them, or only those of other builds and those past MAX_AGE.
export function clearTopicCache(all = true) {
  const s = store();
  if (!s) return;
  try {
    const now = Date.now();
    for (const k of Object.keys(s)) {
      if (!k.startsWith(ROOT)) continue;
      let drop = all || !k.startsWith(PREFIX);
      if (!drop) {
        try {
          drop = now - (JSON.parse(s.getItem(k) ?? "") as { at: number }).at > MAX_AGE;
        } catch {
          drop = true;
        }
      }
      if (drop) s.removeItem(k);
    }
  } catch {
    /* storage unavailable */
  }
}
if (typeof window !== "undefined") clearTopicCache(false);

// Read a topic's cached snapshot once, before its first render.
function hydrate(topic: string) {
  if (data.has(topic)) return;
  try {
    const raw = store()?.getItem(PREFIX + topic);
    if (!raw) return;
    const { at, v } = JSON.parse(raw) as { at: number; v: unknown };
    if (typeof at !== "number" || Date.now() - at > MAX_AGE) {
      store()?.removeItem(PREFIX + topic);
      return;
    }
    data.set(topic, v);
    cachedAt.set(topic, at);
  } catch {
    /* a corrupt entry is ignored and overwritten by the next live event */
  }
}

// Writes are batched: some topics change every few seconds, and serialising is already done (the
// raw event text is stored as is), so this costs one setItem per changed topic every 2 s at most.
function flush() {
  saveTimer = 0;
  const s = store();
  const at = Date.now();
  for (const [t, raw] of unsaved) {
    try {
      s?.setItem(PREFIX + t, `{"at":${at},"v":${raw}}`);
    } catch {
      /* quota exceeded: this topic just is not cached */
    }
  }
  unsaved.clear();
}
function save(topic: string, raw: string) {
  unsaved.set(topic, raw);
  if (!saveTimer) saveTimer = window.setTimeout(flush, 2000);
}
if (typeof window !== "undefined") window.addEventListener("pagehide", () => unsaved.size && flush());

// Drop one topic's data from memory and from the cache (admin mode locked: financial topics).
export function forgetTopic(topic: string) {
  const had = data.delete(topic);
  cachedAt.delete(topic);
  live.delete(topic);
  unsaved.delete(topic);
  try {
    for (const k of Object.keys(store() ?? {})) if (k.startsWith(ROOT) && k.endsWith(":" + topic)) store()?.removeItem(k);
  } catch {
    /* storage unavailable */
  }
  if (had) emit();
}

// Called with the signed-in user's username. If the cache belongs to someone else, or to nobody we
// know of, drop it and blank every topic still showing cached data. Topics that already had a live
// event are this user's own data: they are saved again.
export function setCacheOwner(username: string) {
  const s = store();
  if (!s) return;
  try {
    if (s.getItem(OWNER) === username) return;
    clearTopicCache();
    s.removeItem("whoami:v1");
    let changed = false;
    for (const t of cachedAt.keys()) {
      if (!live.has(t)) {
        data.delete(t);
        changed = true;
      }
    }
    cachedAt.clear();
    for (const t of live) if (!unsaved.has(t)) save(t, JSON.stringify(data.get(t)));
    if (changed) emit();
    s.setItem(OWNER, username);
  } catch {
    /* storage unavailable */
  }
}

function emit() {
  for (const l of listeners) l();
}

async function retryClosed() {
  checkingClosed = true;
  sessionExpired = await checkSession();
  checkingClosed = false;
  if (sessionExpired || ![...wanted.values()].some((count) => count > 0)) return;
  const delay = Math.min(MAX_RETRY, retryDelay * (1 + Math.random() * 0.2));
  retryDelay = Math.min(MAX_RETRY, retryDelay * 2);
  retryTimer = window.setTimeout(() => {
    retryTimer = 0;
    reconnect();
  }, delay);
}

function reconnect() {
  const topics = [...wanted.keys()].filter((t) => (wanted.get(t) ?? 0) > 0).sort();
  const key = topics.join(",");
  if (topics.length && (checkingClosed || retryTimer || sessionExpired)) return;
  if (key === topicsKey && source) return;
  topicsKey = key;
  source?.close();
  source = null;
  if (!topics.length) {
    clearTimeout(retryTimer);
    retryTimer = 0;
    retryDelay = 1000;
    return;
  }
  if (status !== "offline") status = "connecting";
  const es = new EventSource(`/api/stream?topics=${encodeURIComponent(key)}`);
  es.onopen = () => {
    if (source !== es) return;
    retryDelay = 1000;
    status = "live";
    emit();
  };
  es.onerror = () => {
    if (source !== es) return;
    if (es.readyState === EventSource.CLOSED) {
      es.close();
      source = null;
      status = "offline";
      void retryClosed();
    } else {
      status = "connecting";
      void checkSession(); // Native EventSource still owns this reconnect.
    }
    emit();
  };
  for (const t of topics) {
    es.addEventListener(t, (ev) => {
      try {
        const raw = (ev as MessageEvent).data as string;
        data.set(t, JSON.parse(raw));
        live.add(t);
        lastAt = Date.now();
        save(t, raw);
        emit();
      } catch {
        /* a malformed event is dropped; the next one replaces it */
      }
    });
  }
  source = es;
}

// Coming back to the app. iOS suspends a Home Screen app (and a background Safari tab) and drops its
// sockets; after a network change (Wi-Fi to cellular, Tailscale reconnecting) the old connection can
// even look open while nothing arrives, and the server's ": ping" heartbeats never reach this code.
// So after a real absence, check the login first (session.ts reloads if it expired), then always
// open a fresh stream: the server sends every topic's snapshot at once. This also clears a stream
// that gave up while the login looked expired but the reload was held back (once a minute).
const RESUME_AFTER = 30_000;
let hiddenAt = 0;
async function resume() {
  if (await checkSession()) return; // the session is gone: the page is reloading
  clearTimeout(retryTimer);
  retryTimer = 0;
  retryDelay = 1000;
  sessionExpired = false;
  if (checkingClosed) return; // retryClosed is waiting on the same check and reconnects itself
  source?.close();
  source = null;
  topicsKey = "";
  if (status === "live") {
    status = "connecting";
    emit();
  }
  reconnect();
}
if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
      hiddenAt = Date.now();
    } else if (hiddenAt && Date.now() - hiddenAt >= RESUME_AFTER) {
      hiddenAt = 0;
      void resume();
    }
  });
  // Back from the back/forward cache, or the network is back: the old connection is not to be trusted.
  window.addEventListener("pageshow", (e) => e.persisted && void resume());
  window.addEventListener("online", () => void resume());
}

let pending = 0;
function schedule() {
  // Several components mount in the same tick: open one connection for all of them.
  cancelAnimationFrame(pending);
  pending = requestAnimationFrame(reconnect);
}

function subscribe(topic: string) {
  return (l: Listener) => {
    listeners.add(l);
    wanted.set(topic, (wanted.get(topic) ?? 0) + 1);
    schedule();
    return () => {
      listeners.delete(l);
      wanted.set(topic, (wanted.get(topic) ?? 1) - 1);
      schedule();
    };
  };
}

const subs = new Map<string, (l: Listener) => () => void>();

export function useTopic<T>(topic: string): T | undefined {
  if (!subs.has(topic)) {
    hydrate(topic);
    subs.set(topic, subscribe(topic));
  }
  return useSyncExternalStore(subs.get(topic)!, () => data.get(topic) as T | undefined);
}

const statusSub = (l: Listener) => {
  listeners.add(l);
  return () => listeners.delete(l);
};
export function useStreamStatus() {
  return useSyncExternalStore(statusSub, () => status);
}

// When the last event arrived (0 before the first). Read by the status line on its own clock tick,
// so it does not need to subscribe.
export const lastEventAt = () => lastAt;

// When the oldest cached snapshot still on screen was saved (0 when every topic shown is live).
// Only topics with subscribers count, so a page switch that shows cached data reports it.
export function cacheAge(): number {
  let oldest = 0;
  for (const [t, at] of cachedAt) {
    if (live.has(t) || !(wanted.get(t) ?? 0)) continue;
    if (!oldest || at < oldest) oldest = at;
  }
  return oldest;
}
