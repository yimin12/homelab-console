// The Authentik proxy session ends an hour after login (provider access_token_validity). From then on
// every /api request is redirected to auth.dev, which fetch and EventSource cannot follow, so pages
// showed "文件服务正在重启" or 离线 forever (2026-11-08). The Authentik login itself lasts much longer,
// so one full page load signs in again without a prompt. This module notices the lost session and
// does that reload, at most once a minute so a real login problem cannot loop.
const realFetch = window.fetch.bind(window);
const KEY = "hl_relogin_at";
let checking: Promise<boolean> | undefined;

function relogin() {
  let last = 0;
  try { last = Number(sessionStorage.getItem(KEY) || 0); } catch { /* storage blocked: still reload once */ }
  if (Date.now() - last < 60_000) return;
  try { sessionStorage.setItem(KEY, String(Date.now())); } catch { /* ignore */ }
  location.reload();
}

// Asks the outpost directly: a redirect instead of an answer means the session is gone.
async function probeSession() {
  try {
    const r = await realFetch("/api/whoami", {
      redirect: "manual", cache: "no-store", credentials: "same-origin",
      signal: AbortSignal.timeout(5000),
    });
    if (r.type === "opaqueredirect") {
      relogin();
      return true;
    }
  } catch {
    /* offline or the cluster is down: nothing a reload would fix */
  }
  return false;
}

// Share a probe already started by another failed API call or a visibility change.
export function checkSession() {
  return checking ??= probeSession().finally(() => {
    checking = undefined;
  });
}

const isApi = (input: RequestInfo | URL) => {
  const u = new URL(input instanceof Request ? input.url : String(input), location.href);
  return u.origin === location.origin && u.pathname.startsWith("/api/");
};

// Every API call: a failed one (the cross-origin redirect surfaces as a TypeError) or one that ended
// up on another origin triggers the check. The caller still gets the original result.
window.fetch = async (input, init) => {
  try {
    const r = await realFetch(input, init);
    if (r.redirected && new URL(r.url).origin !== location.origin && isApi(input)) void checkSession();
    return r;
  } catch (e) {
    if (isApi(input)) void checkSession();
    throw e;
  }
};

// Coming back to a tab after the hour is the usual case: check before the user sees stale errors.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") void checkSession();
});
