// What a card shows while it has nothing to draw. Four cases, never confused with each other:
//   - the source failed (ok:false or an error)          → amber "error: …"
//   - the topic arrived but holds nothing               → "暂无数据"
//   - still waiting, stream fine                        → "loading…", after 10 s "数据源还没返回"
//   - still waiting, stream down                        → "连不上服务器，正在重试…"
import { useEffect, useState } from "react";
import { useStreamStatus } from "../lib/stream";

type Topicish = { ok?: boolean; error?: unknown } | null | undefined;

export function topicError(topic: unknown): string {
  const t = topic as Topicish;
  if (!t || typeof t !== "object") return "";
  if (t.error) return String(t.error);
  return t.ok === false ? "数据源出错" : "";
}

export function usePendingText(topic: unknown, text?: string): { tone: "error" | "empty" | "wait"; msg: string } {
  const status = useStreamStatus();
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 10000);
    return () => clearTimeout(t);
  }, []);
  const err = text || topicError(topic);
  if (err) return { tone: "error", msg: `error: ${err}` };
  if (topic !== undefined) return { tone: "empty", msg: "暂无数据" };
  if (status === "offline" || (slow && status !== "live")) return { tone: "wait", msg: "连不上服务器，正在重试…" };
  return { tone: "wait", msg: slow ? "数据源还没返回…" : "loading…" };
}

export function Pending({ topic, text, className = "" }: { topic?: unknown; text?: string; className?: string }) {
  const { tone, msg } = usePendingText(topic, text);
  return (
    // Only an error is announced; waiting texts change on every card at once and would flood a
    // screen reader.
    <div role={tone === "error" ? "status" : undefined}
      className={`num flex min-h-[120px] items-center justify-center px-2 text-center text-[12px] ${tone === "error" ? "text-amber" : "text-faint"} ${className}`}>
      $ {msg}
    </div>
  );
}
