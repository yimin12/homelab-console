import { StrictMode, useEffect, type ComponentType } from "react";
import { createRoot } from "react-dom/client";
import { MotionConfig } from "motion/react";
import "./styles.css";
import "./lib/session"; // reloads once when the login expires
import "./lib/standalone"; // Home Screen app: links to other sites open outside the app window
import { Shell } from "./components/Shell";
import { CommandPalette } from "./components/CommandPalette";
import { AdminDialog, AdminLocked } from "./components/AdminDialog";
import { useAdmin } from "./lib/admin";
import { navigate, pageTabs, usePage, useTab } from "./lib/router";
import { ADMIN_TABS } from "./lib/tabs";
import { PageTabs } from "./components/PageTabs";
import { spring } from "./lib/motion";
import { clearTopicCache } from "./lib/stream";
import { Boundary } from "./components/Boundary";
import Home from "./pages/Home";
import Ai from "./pages/Ai";
import Manju from "./pages/Manju";
import Infra from "./pages/Infra";
import Resources from "./pages/Resources";
import Files from "./pages/Files";
import Cards from "./pages/Cards";
import SpendAdvice from "./pages/SpendAdvice";
import Stocks from "./pages/Stocks";
import Code from "./pages/Code";

const PAGE_VIEWS: Record<ReturnType<typeof usePage>["id"], ComponentType<{ tab: string }>> = {
  home: Home, res: Resources, files: Files, cards: Cards, spend: SpendAdvice,
  stocks: Stocks, infra: Infra, ai: Ai, manju: Manju, code: Code,
};

function App() {
  const page = usePage();
  const View = PAGE_VIEWS[page.id];
  const admin = useAdmin();
  const tab = useTab(page);
  const allowedAdminTabs = admin.eligible;
  const tabs = pageTabs(page).filter(([id]) => !ADMIN_TABS.has(id) || allowedAdminTabs);
  const hidden = !!tab && ADMIN_TABS.has(tab) && !allowedAdminTabs;
  const active = hidden ? tabs[0]?.[0] ?? "" : tab ?? "";
  useEffect(() => {
    if (hidden && admin.known && tabs[0]) navigate(`${page.path}/${tabs[0][0]}`, { replace: true });
  }, [hidden, admin.known, page.path, tabs]);
  // The tab title names the page, for history, bookmarks and screen readers.
  useEffect(() => {
    document.title = page.id === "home" ? "Homelab" : `${page.label} · Homelab`;
  }, [page]);
  return (
    // reducedMotion="user": transforms are dropped for people who ask the OS for less motion.
    <MotionConfig reducedMotion="user" transition={spring.soft}>
      <Shell>
        {/* The new page fades up at once in CSS (.page-in); there is no exit animation to wait for. */}
        <div key={page.id} className="page-in">
          {/* A crash outside any card stays inside the page; the shell and navigation keep working. */}
          <Boundary key={page.id} label={page.label} className="card mt-2">
            {page.admin && !admin.unlocked ? <AdminLocked /> : tabs.length ? (
              <>
                <PageTabs page={page} tabs={tabs} active={active} />
                <div id="route-panel" role="tabpanel" aria-labelledby={`tab-${active}`} tabIndex={0}>
                  {/* A crash in one tab keeps the tab bar, and switching tabs starts the next one clean. */}
                  <Boundary key={active} label={`${page.label} · ${active}`} className="card mt-2">
                    <View tab={active} />
                  </Boundary>
                </div>
              </>
            ) : <View tab={active} />}
          </Boundary>
        </div>
      </Shell>
      <CommandPalette />
      <AdminDialog />
    </MotionConfig>
  );
}

// A render crash after loading cached data may come from that data: clear the cache and reload,
// once per tab session, so a bad cache cannot keep the app blank.
function onUncaughtError(err: unknown) {
  console.error(err);
  try {
    if (sessionStorage.getItem("cache-reset")) return;
    sessionStorage.setItem("cache-reset", "1");
  } catch {
    return;
  }
  clearTopicCache();
  location.reload();
}

// A tab that was open across a deploy asks for chunk files that no longer exist (hashed names).
// Vite reports that as vite:preloadError: reload once (per minute) to pick up the new build.
window.addEventListener("vite:preloadError", (e) => {
  try {
    const last = Number(sessionStorage.getItem("chunk-reload") || 0);
    if (Date.now() - last < 60000) return; // already tried; let the widget show its message
    sessionStorage.setItem("chunk-reload", String(Date.now()));
  } catch {
    return;
  }
  e.preventDefault();
  location.reload();
});

// After 10 s without a crash, allow the next crash its own recovery.
setTimeout(() => {
  try {
    sessionStorage.removeItem("cache-reset");
  } catch {
    /* storage unavailable */
  }
}, 10000);

createRoot(document.getElementById("root")!, { onUncaughtError }).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
