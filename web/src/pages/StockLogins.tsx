// 股票 page, accounts card: one button per broker to log in again (backend/brokers.py, admin mode).
// The owner logs in on the broker's own page; the broker sends the browser back to /stocks with the
// outcome in ?login=…&result=… (or Robinhood's answer in &finish=…), taken out of the address at once.
// The admin cookie is SameSite=Strict and does not come with the broker's cross-site redirect, so the
// page finishes here, with same-origin POSTs that carry it: Robinhood's answer to /finish, a SnapTrade
// success to /wake (broker-sync syncs that broker at once).
// - Fidelity, E*TRADE: a button only while SnapTrade reports that connection disabled (a link for a
//   working one would add a second connection and count its accounts twice).
// - Robinhood: always; red when the sync asks for a login. In paste mode the login ends on a page
//   that does not open, and its address is pasted into the box shown here.
// - IBKR: Flex tokens are made in Client Portal, so this only links there, amber in the last 30 days.
import { useEffect, useState } from "react";
import type { BrokerLoginStatus, StockSync } from "../lib/types";

const IBKR_PORTAL = "https://www.interactivebrokers.com/portal/";
const NAME: Record<string, string> = { fidelity: "Fidelity", etrade: "E*Trade", robinhood: "Robinhood", snaptrade: "SnapTrade" };
const RESULT: Record<string, string> = {
  expired: "这次登录已过期或不是从这里发起的（要在 10 分钟内完成），请再点一次",
  declined: "券商拒绝了这次登录",
  connected: "这个券商的连接正常，不需要重新连接",
  no_connection: "SnapTrade 里没有这个券商的连接，第一次连接要在 Financial Brain 里做",
  unknown_broker: "这个券商不能从这里登录",
  bad_callback: "粘贴的地址不对：要复制登录后停住的那个页面的整串地址",
  unreachable: "暂时连不上 broker-sync，请稍后再试",
  upstream: "券商那边返回了错误，请稍后再试",
  not_configured: "这个券商还没有配置",
  abandoned: "连接没有完成（中途关掉了）",
  error: "登录没有成功，可以再试一次",
};
// Codes are from broker-sync and backend/brokers.py; anything else (such as the admin-mode 403's own
// Chinese sentence) is shown as it came.
const isKnown = (code: string) => Object.prototype.hasOwnProperty.call(RESULT, code);
const said = (code: string) => (isKnown(code) ? RESULT[code] : code);
// Not a fixed time: the sync takes as long as the broker does, and the other dashboard replica's
// copy of the stocks topic updates at its next 5-minute fetch.
const DONE: Record<string, string> = {
  robinhood: "Robinhood 已重新登录，正在同步，几分钟内这里会更新",
  snaptrade: "SnapTrade 连接已修复，正在同步，几分钟内这里会更新",
};
const daysTo = (iso: string) => Math.floor((new Date(`${iso}T00:00:00`).getTime() - Date.now()) / 86_400_000);

type Note = { ok: boolean; text: string };

/** What a broker's return left in the address, taken out of it (so a second call finds nothing:
 *  StrictMode runs effects twice, and Robinhood's answer is good for one use only). Anyone can link
 *  here, so only the two brokers that return here and their known outcome codes are taken. */
function takeReturn(): { login: "robinhood" | "snaptrade"; result: string | null; finish: string | null } | null {
  const q = new URLSearchParams(location.search);
  const login = q.get("login"), result = q.get("result"), finish = q.get("finish");
  if (!login || (!result && !finish)) return null;
  for (const k of ["login", "result", "finish"]) q.delete(k);
  const rest = q.toString();
  history.replaceState(history.state, "", location.pathname + (rest ? `?${rest}` : "") + location.hash);
  if (login !== "robinhood" && login !== "snaptrade") return null;
  const known = result === "ok" || (result != null && isKnown(result)) ? result : "error";
  return { login, result: finish && login === "robinhood" ? null : known, finish: login === "robinhood" ? finish : null };
}

const failedNote = (login: string, code: string): Note => ({ ok: false, text: `${NAME[login] ?? login}：${said(code)}` });

async function post(path: string, body: object): Promise<{ ok: boolean; url?: string; mode?: string; error?: string }> {
  try {
    const r = await fetch(path, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" }, body: JSON.stringify(body),
    });
    const j = await r.json().catch(() => ({}));
    return r.ok && j.ok ? j : { ok: false, error: j.error || "error" };
  } catch {
    return { ok: false, error: "unreachable" };
  }
}

export function BrokerLogins({ sync }: { sync: StockSync[] }) {
  const [status, setStatus] = useState<BrokerLoginStatus | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<Note | null>(null);
  const [paste, setPaste] = useState<string | null>(null);  // Robinhood's login page, in paste mode
  const [pasted, setPasted] = useState("");

  // A broker's return: finish it. No "live" guard: StrictMode's second run finds the address empty,
  // and the first run's answer must still be shown.
  useEffect(() => {
    const back = takeReturn();
    if (!back) return;
    const { login, result, finish } = back;
    if (login === "robinhood" && finish) {
      setBusy("finish");
      setNote({ ok: true, text: "正在完成 Robinhood 登录…" });
      void post("/api/brokers/robinhood/finish", { callback: finish }).then((j) => {
        setBusy(null);
        setNote(j.ok ? { ok: true, text: DONE.robinhood } : failedNote(login, j.error ?? "error"));
      });
    } else if (login === "snaptrade" && result === "ok") {
      void post("/api/brokers/wake", { providers: ["snaptrade"] }).then((j) =>
        setNote(j.ok ? { ok: true, text: DONE.snaptrade } : { ok: true, text: "SnapTrade 连接已修复，5 分钟内的下一次同步会更新这里" }));
    } else {
      setNote(failedNote(login, result ?? "error"));
    }
  }, []);

  useEffect(() => {
    let live = true;
    fetch("/api/brokers/status", { headers: { Accept: "application/json" } })
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((j: BrokerLoginStatus) => live && setStatus(j))
      .catch(() => live && setFailed(true));
    return () => { live = false; };
  }, []);

  const start = async (key: string, body: object) => {
    setBusy(key);
    setNote(null);
    const j = await post("/api/brokers/login", body);
    setBusy(null);
    if (!j.ok || !j.url) return setNote({ ok: false, text: said(j.error ?? "error") });
    if (j.mode === "paste") {
      setPaste(j.url);  // a link to click: a window.open after the await is blocked by Safari
    } else {
      window.location.assign(j.url);
    }
  };

  const finish = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy("finish");
    const j = await post("/api/brokers/robinhood/finish", { callback: pasted });
    setBusy(null);
    if (j.ok) {
      setPaste(null);
      setPasted("");
      setNote({ ok: true, text: DONE.robinhood });
    } else setNote({ ok: false, text: `Robinhood：${said(j.error ?? "error")}` });
  };

  const rhSync = sync.find((s) => s.provider === "robinhood_mcp");
  const rhNeeded = rhSync?.status === "reauth_required" || (status != null && !status.robinhood.logged_in);
  const broken = status?.snaptrade.connections?.filter((c) => c.disabled) ?? [];
  const working = status?.snaptrade.connections?.filter((c) => !c.disabled) ?? [];
  const ibkr = status?.ibkr_flex;
  const ibkrDays = ibkr?.expires_on ? daysTo(ibkr.expires_on) : null;
  const btn = (urgent: boolean) => `btn ${urgent ? "border-red/40 text-red" : "text-ink"}`;

  return (
    <div className="mt-2 text-[11px]">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-faint">券商登录</span>
        {failed && <span className="text-amber">读不到登录状态（broker-sync 暂时连不上）</span>}
        {!failed && !status && <span className="text-faint">…</span>}
        {status && (
          <>
            <button type="button" className={btn(rhNeeded)} disabled={busy != null} onClick={() => start("robinhood", { provider: "robinhood" })}
              title="跳到 Robinhood 自己的登录页，登录完自动回到这里">
              {busy === "robinhood" ? "…" : "Robinhood 重新登录"}
            </button>
            {broken.map((c) => (
              <button key={c.broker} type="button" className={btn(true)} disabled={busy != null}
                onClick={() => start(c.broker, { provider: "snaptrade", broker: c.broker })}
                title="SnapTrade 的连接页面，只读，修复这条断开的连接">
                {busy === c.broker ? "…" : `${NAME[c.broker] ?? c.broker} 重新连接`}
              </button>
            ))}
            {working.length > 0 && (
              <span className="text-faint">{working.map((c) => NAME[c.broker] ?? c.broker).join("、")} 连接正常</span>
            )}
            {status.snaptrade.error && <span className="text-amber">SnapTrade 状态读不到</span>}
            {ibkr?.configured && (
              <a href={IBKR_PORTAL} target="_blank" rel="noopener noreferrer"
                className={`hit whitespace-nowrap hover:underline ${ibkrDays != null && ibkrDays <= 30 ? "text-amber" : "text-muted"}`}
                title="Flex token 只能在 IBKR Client Portal 生成：Performance & Reports → Flex Queries → Flex Web Service Configuration。生成后把新 token 交给 Claude 写进三处密钥库">
                IBKR 换 token ↗{ibkr.expires_on ? ` · 到 ${ibkr.expires_on}` : ""}
              </a>
            )}
          </>
        )}
      </div>
      {paste && (
        <form onSubmit={finish} className="inner mt-2 flex flex-wrap items-center gap-2 px-3 py-2">
          <span className="w-full text-muted">
            <a href={paste} target="_blank" rel="noopener noreferrer" className="btn mr-2 text-ink">打开 Robinhood 登录页 ↗</a>
            在新标签页登录。登录完那一页会打不开（地址以 http://127.0.0.1:53682/callback 开头），把地址栏整串复制，粘贴到这里：
          </span>
          <input value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder="http://127.0.0.1:53682/callback?code=…"
            className="num min-w-0 flex-1 rounded bg-white/[0.05] px-2 py-1 text-ink outline-none placeholder:text-faint focus:ring-1 focus:ring-violet" />
          <button type="submit" disabled={busy != null || !pasted.trim()} className="btn text-ink">
            {busy === "finish" ? "…" : "完成登录"}
          </button>
          <button type="button" className="text-faint hover:underline" onClick={() => setPaste(null)}>取消</button>
        </form>
      )}
      {note && <p className={`mt-1.5 ${note.ok ? "text-green" : "text-amber"}`}>{note.text}</p>}
    </div>
  );
}
