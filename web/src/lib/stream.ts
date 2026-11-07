// One EventSource for the whole app. Components subscribe to topics; the server pushes a topic's
// snapshot at once and again whenever it changes. Reconnects on its own (retry: 3000 from server).
import { useSyncExternalStore } from "react";

type Listener = () => void;
const data = new Map<string, unknown>();
const listeners = new Set<Listener>();
const wanted = new Map<string, number>(); // topic -> subscriber count
let source: EventSource | null = null;
let topicsKey = "";
let status: "connecting" | "live" | "offline" = "connecting";
let lastAt = 0; // time of the last event received, for the status line

function emit() {
  for (const l of listeners) l();
}

function reconnect() {
  const topics = [...wanted.keys()].filter((t) => (wanted.get(t) ?? 0) > 0).sort();
  const key = topics.join(",");
  if (key === topicsKey && source) return;
  topicsKey = key;
  source?.close();
  source = null;
  if (!topics.length) return;
  status = "connecting";
  const es = new EventSource(`/api/stream?topics=${encodeURIComponent(key)}`);
  es.onopen = () => {
    status = "live";
    emit();
  };
  es.onerror = () => {
    status = es.readyState === EventSource.CLOSED ? "offline" : "connecting";
    emit();
  };
  for (const t of topics) {
    es.addEventListener(t, (ev) => {
      try {
        data.set(t, JSON.parse((ev as MessageEvent).data));
        lastAt = Date.now();
        emit();
      } catch {
        /* a malformed event is dropped; the next one replaces it */
      }
    });
  }
  source = es;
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
  if (!subs.has(topic)) subs.set(topic, subscribe(topic));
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
