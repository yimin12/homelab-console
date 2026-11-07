// Notes of the Obsidian vault (storage nas-obsidian) open in Obsidian instead of the plain preview
// (user request, 2026-11-07). The web Obsidian is a streamed desktop app with no per-note URL, so the
// backend asks the running app to switch to the note (POST /api/obsidian/open, homelab develop.md
// 19.8) and the page brings up the Obsidian tab. On a Mac the toast also offers the local Obsidian,
// through an obsidian:// link to the configured local vault.
import { useEffect, useState } from "react";

export const OBSIDIAN_STORAGE = "nas-obsidian";
const WEB = "https://obsidian.dev.example.com/";
const LOCAL_VAULT = "Demo Vault";
const isMac = typeof navigator !== "undefined" && /Mac/i.test(navigator.platform || navigator.userAgent);

export const isObsidianNote = (s: string, p: string) => s === OBSIDIAN_STORAGE && /\.(md|canvas)$/i.test(p);

type Result = { p: string; ok: boolean; error?: string };
const EVENT = "obsidian-open-result";

// Call from the click handler: the tab has to be opened before any await, or the popup blocker stops it.
// One named tab, so every note reuses the same Obsidian session.
export function openInObsidian(p: string) {
  window.open(WEB, "homelab-obsidian");
  const done = (r: Result) => window.dispatchEvent(new CustomEvent<Result>(EVENT, { detail: r }));
  fetch("/api/obsidian/open", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "dashboard" },
    body: JSON.stringify({ p }),
  })
    .then(async (r) => {
      const j = await r.json().catch(() => ({}));
      done({ p, ok: r.ok && j.ok !== false, error: j.error });
    })
    .catch(() => done({ p, ok: false, error: "连不上服务器" }));
}

const localLink = (p: string) =>
  `obsidian://open?vault=${encodeURIComponent(LOCAL_VAULT)}&file=${encodeURIComponent(p.replace(/^\/+/, "").replace(/\.md$/i, ""))}`;

// Mounted once on the 文件 page: says what happened and, on a Mac, offers the local app. On phones it
// sits above the bottom navigation (QA 2026-11-07: at 390 px the nav covered it).
export function ObsidianToast() {
  const [r, setR] = useState<Result | null>(null);
  useEffect(() => {
    let t = 0;
    const on = (e: Event) => {
      setR((e as CustomEvent<Result>).detail);
      clearTimeout(t);
      t = window.setTimeout(() => setR(null), 9000);
    };
    window.addEventListener(EVENT, on);
    return () => {
      window.removeEventListener(EVENT, on);
      clearTimeout(t);
    };
  }, []);
  if (!r) return null;
  const name = r.p.split("/").pop();
  return (
    <div role="status" className="card fixed right-3 bottom-[calc(max(12px,env(safe-area-inset-bottom))+76px)] left-3 z-50 flex items-center gap-3 px-4 py-3 text-[12px] md:right-4 md:bottom-10 md:left-auto md:max-w-[420px]">
      <span className={`min-w-0 flex-1 ${r.ok ? "text-ink" : "text-amber"}`}>
        {r.ok ? <>已在 Obsidian 网页版打开 <span className="text-violet">{name}</span></> : <>没能在 Obsidian 里打开 {name}：{r.error || "出错了"}</>}
      </span>
      {isMac && <a className="btn shrink-0" href={localLink(r.p)}>用本机 Obsidian 打开</a>}
      <button type="button" className="btn shrink-0" aria-label="关闭提示" onClick={() => setR(null)}>×</button>
    </div>
  );
}
