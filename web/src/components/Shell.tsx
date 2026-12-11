// App frame: a static aurora and circuit texture behind everything, a collapsible left sidebar on
// desktop (pages, search, connection state, user), a tmux-style status line along the bottom, and a
// bottom tab bar on phones. The active-page pill slides between items.
//
// Keyboard: 1–9 open a page, [ and ] step through pages, / opens search (⌘K works too). Pages of a
// section (财富: 信用卡, 消费建议, 股票) sit under one entry that opens on click; their keys stay the same.
//
// Smoothness: the bars are opaque (a backdrop blur is recomputed every frame something moves behind
// it), and collapsing the sidebar changes width at once instead of animating layout every frame.
import { useEffect, useState, type ReactNode } from "react";
import { motion } from "motion/react";
import { spring } from "../lib/motion";
import { navigate, SECTIONS, useNavPages, usePage, type Page, type SectionId } from "../lib/router";
import { cacheAge, lastEventAt, useStreamStatus } from "../lib/stream";
import { useWhoami } from "../lib/whoami";
import { showPalette } from "./CommandPalette";
import { AdminButton } from "./AdminDialog";
import { IconCard, IconChart, IconChevron, IconCode, IconFilm, IconFolder, IconGauge, IconHome, IconSave, IconSearch, IconServer, IconSidebar, IconSpark, IconWallet } from "./icons";

const ICONS: Record<Page["id"], typeof IconHome> = { home: IconHome, res: IconGauge, files: IconFolder, cards: IconCard, spend: IconSave, stocks: IconChart, infra: IconServer, ai: IconSpark, manju: IconFilm, code: IconCode };

const SECTION_ICONS: Record<SectionId, typeof IconHome> = { wealth: IconWallet };

// The navigation as entries: a page on its own, or a section holding its pages (kept in page order,
// so n stays the page's number key).
type Item = { page: Page; n: number };
type Entry = ({ kind: "page" } & Item) | { kind: "section"; id: SectionId; items: Item[] };
function entries(pages: Page[]): Entry[] {
  const out: Entry[] = [];
  pages.forEach((page, i) => {
    const last = out[out.length - 1];
    if (!page.section) out.push({ kind: "page", page, n: i + 1 });
    else if (last?.kind === "section" && last.id === page.section) last.items.push({ page, n: i + 1 });
    else out.push({ kind: "section", id: page.section, items: [{ page, n: i + 1 }] });
  });
  return out;
}

// A section remembers whether it is open, and opens by itself when one of its pages is shown.
function useSectionOpen(id: SectionId, holdsActive: boolean): [boolean, () => void] {
  const key = `nav-${id}`;
  const [open, setOpen] = useState(() => {
    try {
      return localStorage.getItem(key) === "open";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    if (holdsActive) setOpen(true);
  }, [holdsActive]);
  const toggle = () =>
    setOpen((v) => {
      try {
        localStorage.setItem(key, v ? "closed" : "open");
      } catch {
        /* storage may be unavailable */
      }
      return !v;
    });
  return [open, toggle];
}

function NavPill() {
  return (
    <motion.span layoutId="nav-pill" transition={spring.snappy}
      className="absolute inset-0 rounded-md border border-violet/30 bg-gradient-to-r from-violet/25 to-blue/10">
      <span className="absolute top-2 bottom-2 left-0 w-[2px] rounded-full bg-violet shadow-[0_0_8px_var(--color-violet)]" />
    </motion.span>
  );
}

function NavItem({ page: p, n, active, collapsed, child }: Item & { active: boolean; collapsed: boolean; child?: boolean }) {
  const Icon = ICONS[p.id];
  return (
    <button onClick={() => navigate(p.path)} title={`${p.label}（${n}）`} aria-current={active ? "page" : undefined}
      className={`relative flex items-center gap-3 overflow-hidden rounded-md px-3 transition-colors ${child ? "h-10 text-[13.5px]" : "h-11 text-[14px]"} ${child && collapsed ? "bg-white/[0.03]" : ""} ${active ? "text-ink" : "text-muted hover:text-ink"}`}>
      {active && <NavPill />}
      <Icon size={child ? 17 : 19} className="relative shrink-0" />
      {!collapsed && <span className="relative whitespace-nowrap">{p.label}</span>}
      {!collapsed && <kbd className="key relative ml-auto">{n}</kbd>}
    </button>
  );
}

// A section in the sidebar: its name with a chevron; a click shows or hides its pages underneath.
// While it is closed and one of its pages is shown, the section itself carries the active pill.
function NavSection({ id, items, current, collapsed }: { id: SectionId; items: Item[]; current: Page; collapsed: boolean }) {
  const holdsActive = items.some((it) => it.page.id === current.id);
  const [open, toggle] = useSectionOpen(id, holdsActive);
  const Icon = SECTION_ICONS[id];
  const { label } = SECTIONS[id];
  return (
    <div className="flex flex-col gap-1">
      <button onClick={toggle} aria-expanded={open} title={label}
        className={`relative flex h-11 items-center gap-3 overflow-hidden rounded-md px-3 text-[14px] transition-colors ${holdsActive ? "text-ink" : "text-muted hover:text-ink"}`}>
        {holdsActive && !open && <NavPill />}
        <Icon size={19} className="relative shrink-0" />
        {!collapsed && <span className="relative whitespace-nowrap">{label}</span>}
        {!collapsed && <IconChevron size={15} className={`relative ml-auto shrink-0 text-faint transition-transform ${open ? "rotate-90" : ""}`} />}
      </button>
      {open && (
        <div className={`flex flex-col gap-1 ${collapsed ? "" : "ml-[21px] border-l border-line pl-2"}`}>
          {items.map((it) => <NavItem key={it.page.id} {...it} active={it.page.id === current.id} collapsed={collapsed} child />)}
        </div>
      )}
    </div>
  );
}

// The phone tab bar's section tab: a tap opens a small menu of its pages above the bar.
function TabSection({ id, items, current }: { id: SectionId; items: Item[]; current: Page }) {
  const [open, setOpen] = useState(false);
  const active = items.some((it) => it.page.id === current.id);
  const Icon = SECTION_ICONS[id];
  return (
    <>
      <button onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-current={active ? "page" : undefined}
        className={`relative flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-xl py-2 text-[10px] tracking-tighter ${active ? "text-ink" : "text-faint"}`}>
        {active && <motion.span layoutId="tab-pill" transition={spring.snappy} className="absolute inset-0 rounded-xl bg-violet/20" />}
        <Icon size={19} className="relative" />
        <span className="relative max-w-full truncate whitespace-nowrap">{SECTIONS[id].label}</span>
      </button>
      {open && (
        <>
          <button aria-label="关闭" className="fixed inset-0 -z-10 cursor-default" onClick={() => setOpen(false)} />
          <div role="menu" className="absolute right-0 bottom-[calc(100%+8px)] left-0 flex gap-1 rounded-2xl border border-line bg-[#0c0919] p-1.5 shadow-[0_-8px_24px_-8px_rgb(0_0_0/0.7)]">
            {items.map(({ page: p }) => {
              const PIcon = ICONS[p.id];
              const on = p.id === current.id;
              return (
                <button key={p.id} role="menuitem" onClick={() => { setOpen(false); navigate(p.path); }}
                  className={`flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-xl py-2 text-[11px] ${on ? "bg-violet/20 text-ink" : "text-muted"}`}>
                  <PIcon size={18} />
                  <span className="max-w-full truncate">{p.label}</span>
                </button>
              );
            })}
          </div>
        </>
      )}
    </>
  );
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

// Page shortcuts. Ignored while typing, with a modifier held, or when a dialog is open.
function useKeys(page: Page, PAGES: Page[]) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.repeat || e.defaultPrevented) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      if (document.querySelector("[role=dialog]")) return;
      const i = PAGES.findIndex((p) => p.id === page.id);
      let to: Page | undefined;
      if (/^[1-9]$/.test(e.key)) to = PAGES[+e.key - 1];
      else if (e.key === "]") to = PAGES[(i + 1) % PAGES.length];
      else if (e.key === "[") to = PAGES[(i - 1 + PAGES.length) % PAGES.length];
      else if (e.key === "/") {
        e.preventDefault();
        showPalette();
        return;
      }
      if (to) {
        e.preventDefault();
        navigate(to.path);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [page, PAGES]);
}

export function Shell({ children }: { children: ReactNode }) {
  const page = usePage();
  const status = useStreamStatus();
  const user = useWhoami();
  const PAGES = useNavPages();
  const [collapsed, toggle] = useCollapsed();
  const width = collapsed ? 76 : 232;
  useKeys(page, PAGES);

  return (
    <div className="relative min-h-screen">
      <div className="aurora" aria-hidden><i /><i /><i /></div>
      <div className="texture" aria-hidden />

      {/* Desktop sidebar */}
      {/* Safe areas (all 0 outside a Home Screen app): a phone in landscape is wider than md and gets
          this sidebar, so it grows by the notch on the left and keeps its items clear of it. */}
      <aside
        style={{ width: `calc(${width}px + var(--safe-left))` }}
        className="scroll-thin fixed top-0 bottom-0 left-0 z-30 hidden flex-col gap-2 overflow-y-auto border-r border-line bg-[#0c0919] pt-[calc(1.25rem+var(--safe-top))] pr-3 pb-[calc(1.25rem+var(--safe-bottom))] pl-[calc(0.75rem+var(--safe-left))] md:flex [&>*]:shrink-0"
      >
        <button onClick={() => navigate("/")} className="flex h-10 items-center gap-2.5 overflow-hidden px-2.5 text-left">
          <img src="/favicon.svg" alt="" className="h-8 w-8 shrink-0" />
          {!collapsed && (
            <span className="num text-[15px] whitespace-nowrap text-ink">
              homelab:{page.short === "~" ? "~" : `~/${page.short}`}$<span className="cursor" />
            </span>
          )}
        </button>

        <button onClick={showPalette}
          className="mt-3 mb-2 flex h-10 items-center gap-3 overflow-hidden rounded-md border border-line bg-white/[0.03] px-3 text-[13px] text-faint transition-colors hover:text-ink">
          <IconSearch size={17} className="shrink-0" />
          {!collapsed && (<><span className="whitespace-nowrap">搜索</span><kbd className="key ml-auto">/</kbd></>)}
        </button>

        <nav aria-label="页面" className="flex flex-col gap-1">
          {entries(PAGES).map((e) =>
            e.kind === "page"
              ? <NavItem key={e.page.id} page={e.page} n={e.n} active={e.page.id === page.id} collapsed={collapsed} />
              : <NavSection key={e.id} id={e.id} items={e.items} current={page} collapsed={collapsed} />,
          )}
        </nav>

        <div className="mt-auto flex flex-col gap-2">
          <div className="flex items-center gap-2.5 overflow-hidden px-3 text-[12px] text-faint" title="实时数据连接">
            <span className={`h-2 w-2 shrink-0 rounded-full ${status === "live" ? "bg-green shadow-[0_0_6px_var(--color-green)]" : status === "connecting" ? "bg-amber" : "bg-red"}`} />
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
          <AdminButton collapsed={collapsed} />
          <button onClick={toggle} title={collapsed ? "展开侧栏" : "收起侧栏"}
            className="flex h-9 items-center gap-3 rounded-md px-3 text-faint transition-colors hover:bg-white/5 hover:text-ink">
            <IconSidebar size={18} className="shrink-0" />
            {!collapsed && <span className="text-[12px] whitespace-nowrap">收起</span>}
          </button>
        </div>
      </aside>

      <StatusLine page={page} pages={PAGES} status={status} user={user} left={`calc(${width}px + var(--safe-left))`} />

      {/* Mobile bottom tabs */}
      <nav className="fixed right-[calc(0.75rem+var(--safe-right))] bottom-[max(12px,var(--safe-bottom))] left-[calc(0.75rem+var(--safe-left))] z-30 flex gap-1 rounded-2xl border border-line bg-[#0c0919] p-1.5 shadow-[0_-8px_24px_-8px_rgb(0_0_0/0.7)] md:hidden">
        {entries(PAGES).map((e) => {
          if (e.kind === "section") return <TabSection key={e.id} id={e.id} items={e.items} current={page} />;
          const p = e.page;
          const Icon = ICONS[p.id];
          const active = p.id === page.id;
          return (
            <button key={p.id} onClick={() => navigate(p.path)} aria-current={active ? "page" : undefined}
              className={`relative flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-xl py-2 text-[10px] tracking-tighter ${active ? "text-ink" : "text-faint"}`}>
              {active && <motion.span layoutId="tab-pill" transition={spring.snappy} className="absolute inset-0 rounded-xl bg-violet/20" />}
              <Icon size={19} className="relative" />
              <span className="relative max-w-full truncate whitespace-nowrap">{p.label}</span>
            </button>
          );
        })}
        <button onClick={showPalette} className="flex w-10 shrink-0 flex-col items-center justify-center gap-0.5 text-[10px] text-faint">
          <IconSearch size={19} />搜索
        </button>
      </nav>

      {/* The page starts below the status bar (the Home Screen app draws under it) and clears the
          bottom tab bar, which itself sits above the home indicator. */}
      <main style={{ paddingLeft: `calc(${width}px + var(--safe-left))` }}
        className="relative z-10 pr-[var(--safe-right)] max-md:!pl-[var(--safe-left)]">
        <div className="mx-auto max-w-[1680px] px-4 pt-[calc(1.25rem+var(--safe-top))] pb-[calc(7rem+var(--safe-bottom))] sm:px-6 md:px-8 md:pt-[calc(1.5rem+var(--safe-top))] md:pb-[calc(4rem+var(--safe-bottom))]">
          <Prompt page={page} status={status} />
          {children}
        </div>
      </main>
    </div>
  );
}

// The old board's title line, now a live prompt: the command for the page types itself out.
const COMMANDS: Record<Page["id"], string> = {
  home: "./dashboard --live --where me",
  res: "htop --every-host --tree",
  files: "rclone lsf --all-remotes",
  cards: "benefits --month now --left",
  spend: "claude advise --spend 36mo --cut",
  stocks: "portfolio --all-brokers --read-only",
  infra: "kubectl get nodes,pvc --watch",
  ai: "agents --router haiku && claude usage --30d",
  manju: "tail -f ai-manju/build/*/metrics.jsonl",
  code: "git log --repos 5 | pipeline --watch",
};

function Prompt({ page, status }: { page: Page; status: string }) {
  const cmd = COMMANDS[page.id];
  return (
    <div className="mb-5 flex items-center gap-3 overflow-hidden">
      <h1 key={page.id} className="glow num flex min-w-0 items-baseline gap-2 text-[20px] font-semibold whitespace-nowrap text-violet sm:text-[24px]">
        <span>homelab:{page.short === "~" ? "~" : `~/${page.short}`}$</span>
        <span className="min-w-0 truncate text-[14px] font-normal text-muted sm:text-[15px]">
          <span className="typed" style={{ ["--n" as string]: cmd.length }}>{cmd}</span>
        </span>
        <span className="cursor" />
      </h1>
      <span className={`num ml-auto shrink-0 rounded-md border px-2 py-0.5 text-[11px] md:hidden ${status === "live" ? "border-green/30 text-green" : status === "connecting" ? "border-amber/30 text-amber" : "border-red/40 text-red"}`}>
        {status === "live" ? "● live" : "○ " + status}
      </span>
    </div>
  );
}

// tmux-style status line: session name, the pages as numbered windows (the current one starred),
// then the stream state, seconds since the last event, the clock and the user. Only this small
// component re-renders every second.
function StatusLine({ page, pages: PAGES, status, user, left }: { page: Page; pages: Page[]; status: string; user: string; left: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const last = lastEventAt();
  const cached = cacheAge();
  const ago = (t: number) => {
    const a = Math.max(0, Math.round((now - t) / 1000));
    return a < 60 ? `${a}s` : a < 3600 ? `${Math.floor(a / 60)}m` : `${Math.floor(a / 3600)}h`;
  };
  const clock = new Date(now).toLocaleTimeString("en-GB", { hour12: false });
  const tone = status === "live" ? "text-green" : status === "connecting" ? "text-amber" : "text-red";
  return (
    <footer style={{ left }} className="statusline fixed right-0 bottom-0 z-30 hidden h-[calc(1.75rem+var(--safe-bottom))] items-stretch border-t border-line bg-[#0c0919] pr-[var(--safe-right)] pb-[var(--safe-bottom)] text-faint md:flex">
      <span className="flex items-center bg-violet px-3 font-semibold text-[#0b0817]">homelab</span>
      <nav aria-label="窗口" className="flex items-stretch">
        {PAGES.map((p, i) => {
          const active = p.id === page.id;
          return (
            <button key={p.id} onClick={() => navigate(p.path)} aria-current={active ? "page" : undefined}
              className={`flex items-center px-2.5 transition-colors ${active ? "bg-violet/20 text-ink" : "hover:text-ink"}`}>
              {i + 1}:{p.short}{active ? "*" : ""}
            </button>
          );
        })}
      </nav>
      <span className="ml-auto flex min-w-0 items-center gap-4 px-3 whitespace-nowrap">
        <span className="hidden lg:inline"><kbd className="key">1-{PAGES.length}</kbd> 切页 <kbd className="key">/</kbd> 搜索</span>
        <span className={tone}>● {status}</span>
        <span title={cached ? "显示的是上次的数据，正在等服务器推送" : undefined}>
          {cached ? <span className="text-amber">cache {ago(cached)} old</span> : last ? `sse ${ago(last)} ago` : "sse —"}
        </span>
        <span className="hidden text-muted lg:inline">{clock}</span>
        {user && <span className="hidden max-w-[16ch] truncate text-blue xl:inline">{user}@sso</span>}
      </span>
    </footer>
  );
}
