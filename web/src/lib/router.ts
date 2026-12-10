// A handful of pages do not need a router library: the path lives in the History API.
import { useMemo, useSyncExternalStore, type MouseEvent } from "react";
import { PAGE_TABS, type Tab } from "./tabs";
import { useAdmin } from "./admin";

// admin: a financial page, shown only in admin mode (lib/admin.ts). group: shown only to the admins group
// (no password; the backend streams its topic to that group only). nav: false keeps a page out of the
// sidebar, tab bar, status line and number keys; it still opens by path, from search and from its 首页 tile.
export type Page = { id: "home" | "res" | "files" | "cards" | "spend" | "stocks" | "infra" | "ai" | "manju" | "code"; path: string; label: string; short: string; admin?: boolean; group?: boolean; nav?: boolean; section?: SectionId };

// A section folds its pages under one entry in the sidebar (open on click) and the phone tab bar
// (a small menu). The status line and the number keys still list the pages one by one.
export type SectionId = "wealth";
export const SECTIONS: Record<SectionId, { label: string }> = { wealth: { label: "财富" } };
export const PAGES: Page[] = [
  { id: "home", path: "/", label: "首页", short: "~" },
  { id: "res", path: "/resources", label: "资源", short: "res" },
  { id: "files", path: "/files", label: "文件", short: "files" },
  { id: "cards", path: "/cards", label: "信用卡", short: "cards", admin: true, section: "wealth" },
  { id: "spend", path: "/spend", label: "消费建议", short: "spend", admin: true, section: "wealth" },
  { id: "stocks", path: "/stocks", label: "股票", short: "stocks", admin: true, section: "wealth" },
  { id: "infra", path: "/infra", label: "基础设施", short: "infra" },
  { id: "ai", path: "/ai", label: "AI · Agents", short: "ai" },
  { id: "manju", path: "/manju", label: "AI 漫剧", short: "manju", group: true, nav: false },
  { id: "code", path: "/code", label: "代码", short: "code" },
];

export function pageTabs(page: Page): readonly Tab[] {
  const tabs: Partial<Record<Page["id"], readonly Tab[]>> = PAGE_TABS;
  return tabs[page.id] ?? [];
}

export function tabPath(page: Page, tab: string) {
  return `${page.path}/${tab}`;
}

function pageFor(path: string): Page {
  const root = path.split("/")[1];
  return PAGES.find((p) => p.path === `/${root}`) ?? PAGES[0];
}

function canonicalPath(url: URL) {
  if (url.pathname.replace(/\/+$/, "") === "/agents") return "/ai/command" + url.search;
  const child = url.pathname.split("/")[2];
  const page = pageFor(url.pathname);
  const tabs = pageTabs(page);
  if (!tabs.length) return url.pathname + url.search + url.hash;
  const legacyAiTab = page.id === "ai" && !child && tabs.some(([id]) => url.hash === `#${id}`);
  const requested = page.id === "stocks" && url.searchParams.has("login") ? "accounts"
    : legacyAiTab ? url.hash.slice(1) : child;
  const tab = tabs.find(([id]) => id === requested) ?? tabs[0];
  return tabPath(page, tab[0]) + url.search + (legacyAiTab ? "" : url.hash);
}

function normalizeLocation() {
  const current = location.pathname + location.search + location.hash;
  const canonical = canonicalPath(new URL(location.href));
  if (current !== canonical) history.replaceState(history.state, "", canonical);
}
normalizeLocation();

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());
window.addEventListener("popstate", () => {
  normalizeLocation();
  notify();
});

// sessionStorage key: the /files?s=&p=&f= link this app is about to open (pages/Files.tsx opens the file in the
// reader only for that exact link, never for one that came from outside).
export const FILES_OPEN = "files-open";

export function navigate(path: string, { replace = false } = {}) {
  const canonical = canonicalPath(new URL(path, location.origin));
  if (canonical === location.pathname + location.search + location.hash) return;
  if (replace) history.replaceState(history.state, "", canonical);
  else history.pushState(null, "", canonical);
  window.scrollTo({ top: 0 });
  notify();
}

export function followRoute(event: MouseEvent<HTMLAnchorElement>) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  navigate(event.currentTarget.pathname + event.currentTarget.search + event.currentTarget.hash);
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

function usePath() {
  return useSyncExternalStore(subscribe, () => location.pathname);
}

export function usePage(): Page {
  return pageFor(usePath());
}

export function useTab(page: Page) {
  const path = usePath();
  const tabs = pageTabs(page);
  return tabs.find(([id]) => tabPath(page, id) === path)?.[0] ?? tabs[0]?.[0];
}

// The pages in the navigation: financial ones only in admin mode, group ones only to the admins group.
export function useVisiblePages(): Page[] {
  const { unlocked, eligible } = useAdmin();
  return useMemo(() => PAGES.filter((p) => (unlocked || !p.admin) && (eligible || !p.group)), [unlocked, eligible]);
}

// The pages in the sidebar, tab bar and status line (and on the number keys): the visible ones minus nav: false.
export function useNavPages(): Page[] {
  const visible = useVisiblePages();
  return useMemo(() => visible.filter((p) => p.nav !== false), [visible]);
}
