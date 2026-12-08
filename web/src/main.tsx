import { StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { MotionConfig } from "motion/react";
import "./styles.css";
import "./lib/session"; // reloads once when the login expires
import { Shell } from "./components/Shell";
import { CommandPalette } from "./components/CommandPalette";
import { AdminDialog, AdminLocked } from "./components/AdminDialog";
import { useAdmin } from "./lib/admin";
import { usePage } from "./lib/router";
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

function App() {
  const page = usePage();
  const admin = useAdmin();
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
            {page.admin && !admin.unlocked ? <AdminLocked /> : page.id === "home" ? <Home /> : page.id === "res" ? <Resources /> : page.id === "files" ? <Files /> : page.id === "cards" ? <Cards /> : page.id === "spend" ? <SpendAdvice /> : page.id === "stocks" ? <Stocks /> : page.id === "ai" ? <Ai /> : page.id === "manju" ? <Manju /> : page.id === "code" ? <Code /> : <Infra />}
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
