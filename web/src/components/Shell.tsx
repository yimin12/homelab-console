// App frame: drifting aurora behind everything, a collapsible left sidebar on desktop (pages, search,
// connection state, user) and a bottom tab bar on phones. The active-page pill slides between items.
import { useEffect, useState, type ReactNode } from "react";
import { motion } from "motion/react";
import { spring } from "../lib/motion";
import { navigate, PAGES, usePage, type Page } from "../lib/router";
import { useStreamStatus } from "../lib/stream";
import { showPalette } from "./CommandPalette";
import { IconBot, IconHome, IconSearch, IconServer, IconSidebar, IconSpark } from "./icons";

const ICONS: Record<Page["id"], typeof IconHome> = { home: IconHome, infra: IconServer, ai: IconSpark, agents: IconBot };

function useWhoami() {
  const [name, setName] = useState<string>("");
  useEffect(() => {
    fetch("/api/whoami").then((r) => (r.ok ? r.json() : null)).then((u) => u && setName(u.name)).catch(() => {});
  }, []);
  return name;
}

function useCollapsed(): [boolean, () => void] {
  const [c, setC] = useState(() => {
    try {
      return localStorage.getItem("sidebar") === "collapsed";
    } catch {
      return false;
    }
  });
  const toggle = () =>
    setC((v) => {
      try {
        localStorage.setItem("sidebar", v ? "open" : "collapsed");
      } catch {
        /* storage may be unavailable */
      }
      return !v;
    });
  return [c, toggle];
}

export function Shell({ children }: { children: ReactNode }) {
  const page = usePage();
  const status = useStreamStatus();
  const user = useWhoami();
  const [collapsed, toggle] = useCollapsed();
  const width = collapsed ? 76 : 232;

  return (
    <div className="relative min-h-screen">
      <div className="aurora" aria-hidden><i /><i /><i /></div>
      <div className="texture" aria-hidden />

      {/* Desktop sidebar */}
      <motion.aside
        animate={{ width }}
        transition={spring.layout}
        className="fixed top-0 bottom-0 left-0 z-30 hidden flex-col gap-2 border-r border-line bg-[#0d0a1c]/70 px-3 py-5 backdrop-blur-xl md:flex"
      >
        <button onClick={() => navigate("/")} className="flex h-10 items-center gap-2.5 overflow-hidden px-2.5 text-left">
          <img src="/favicon.svg" alt="" className="h-8 w-8 shrink-0" />
          {!collapsed && (
            <motion.span initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="num text-[15px] whitespace-nowrap text-ink">
              homelab:{page.short === "~" ? "~" : `~/${page.short}`}$<span className="cursor" />
            </motion.span>
          )}
        </button>

        <button onClick={showPalette}
          className="mt-3 mb-2 flex h-10 items-center gap-3 overflow-hidden rounded-xl border border-line bg-white/[0.03] px-3 text-[13px] text-faint transition hover:text-ink">
          <IconSearch size={17} className="shrink-0" />
          {!collapsed && (<><span className="whitespace-nowrap">搜索</span><kbd className="num ml-auto text-[11px]">⌘K</kbd></>)}
        </button>

        <nav className="flex flex-col gap-1">
          {PAGES.map((p) => {
            const Icon = ICONS[p.id];
            const active = p.id === page.id;
            return (
              <button key={p.id} onClick={() => navigate(p.path)} title={p.label}
                className={`relative flex h-11 items-center gap-3 overflow-hidden rounded-xl px-3 text-[14px] transition-colors ${active ? "text-ink" : "text-muted hover:text-ink"}`}>
                {active && (
                  <motion.span layoutId="nav-pill" transition={spring.snappy}
                    className="absolute inset-0 rounded-xl border border-violet/30 bg-gradient-to-r from-violet/25 to-blue/10 shadow-[0_6px_20px_-8px_rgb(135_113_246/0.6)]" />
                )}
                <Icon size={19} className="relative shrink-0" />
                {!collapsed && <span className="relative whitespace-nowrap">{p.label}</span>}
              </button>
            );
          })}
        </nav>

        <div className="mt-auto flex flex-col gap-2">
          <div className="flex items-center gap-2.5 overflow-hidden px-3 text-[12px] text-faint" title="实时数据连接">
            <span className={`relative flex h-2 w-2 shrink-0`}>
              {status === "live" && <span className="absolute inset-0 animate-ping rounded-full bg-green/60" />}
              <span className={`relative h-2 w-2 rounded-full ${status === "live" ? "bg-green" : status === "connecting" ? "bg-amber" : "bg-red"}`} />
            </span>
            {!collapsed && <span className="whitespace-nowrap">{status === "live" ? "实时" : status === "connecting" ? "连接中" : "离线"}</span>}
          </div>
          {user && (
            <div className="flex items-center gap-2.5 overflow-hidden px-2 py-1">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-violet to-blue text-[13px] font-semibold">
                {user.slice(0, 1).toUpperCase()}
              </span>
              {!collapsed && <span className="truncate text-[13px] text-muted">{user}</span>}
            </div>
          )}
          <button onClick={toggle} title={collapsed ? "展开侧栏" : "收起侧栏"}
            className="flex h-9 items-center gap-3 rounded-xl px-3 text-faint transition hover:bg-white/5 hover:text-ink">
            <IconSidebar size={18} className="shrink-0" />
            {!collapsed && <span className="text-[12px] whitespace-nowrap">收起</span>}
          </button>
        </div>
      </motion.aside>

      {/* Mobile bottom tabs */}
      <nav className="fixed right-3 bottom-[max(12px,env(safe-area-inset-bottom))] left-3 z-30 flex gap-1 rounded-2xl border border-line bg-[#0d0a1c]/80 p-1.5 backdrop-blur-xl md:hidden">
        {PAGES.map((p) => {
          const Icon = ICONS[p.id];
          const active = p.id === page.id;
          return (
            <button key={p.id} onClick={() => navigate(p.path)}
              className={`relative flex flex-1 flex-col items-center gap-0.5 rounded-xl py-2 text-[11px] ${active ? "text-ink" : "text-faint"}`}>
              {active && <motion.span layoutId="tab-pill" transition={spring.snappy} className="absolute inset-0 rounded-xl bg-violet/20" />}
              <Icon size={19} className="relative" />
              <span className="relative">{p.label}</span>
            </button>
          );
        })}
        <button onClick={showPalette} className="flex w-14 flex-col items-center justify-center gap-0.5 text-[11px] text-faint">
          <IconSearch size={19} />搜索
        </button>
      </nav>

      <motion.main
        animate={{ paddingLeft: width }}
        transition={spring.layout}
        className="relative z-10 max-md:!pl-0"
      >
        <div className="mx-auto max-w-[1680px] px-4 pt-5 pb-28 sm:px-6 md:px-8 md:pt-6 md:pb-12">
          <Prompt page={page} status={status} />
          {children}
        </div>
      </motion.main>
    </div>
  );
}

// The old board's title line, now a live prompt: the command for the page types itself out.
const COMMANDS: Record<Page["id"], string> = {
  home: "./dashboard --live --where me",
  infra: "kubectl get nodes,pvc --watch",
  ai: "claude usage --by machine --30d",
  agents: "agents --router haiku --workers k8s",
};

function Prompt({ page, status }: { page: Page; status: string }) {
  const cmd = COMMANDS[page.id];
  return (
    <div className="mb-5 flex items-center gap-3 overflow-hidden">
      <h1 key={page.id} className="glow num flex min-w-0 items-baseline gap-2 text-[20px] font-semibold whitespace-nowrap text-violet sm:text-[24px]">
        <span>homelab:{page.short === "~" ? "~" : `~/${page.short}`}$</span>
        <span className="truncate text-[14px] font-normal text-muted sm:text-[15px]">
          {cmd.split("").map((ch, i) => (
            <motion.span key={i} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.15 + i * 0.022, duration: 0.01 }}>
              {ch}
            </motion.span>
          ))}
        </span>
        <span className="cursor" />
      </h1>
      <span className={`num ml-auto hidden shrink-0 rounded-full border px-2.5 py-0.5 text-[11px] sm:inline ${status === "live" ? "border-green/30 text-green" : "border-amber/30 text-amber"}`}>
        {status === "live" ? "● live" : "○ " + status}
      </span>
    </div>
  );
}
