// A handful of pages do not need a router library: the path lives in the History API.
import { useMemo, useSyncExternalStore } from "react";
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

// Old paths that now live inside another page: the path is rewritten in place (no extra history
// entry) and the hash picks the section. /agents was its own page until it joined AI on 2026-11-08.
const ALIASES: Record<string, string> = { "/agents": "/ai#command" };
function resolveAlias() {
  const to = ALIASES[location.pathname];
  if (to) history.replaceState(null, "", to.replace("#", location.search + "#"));
}
resolveAlias();

const listeners = new Set<() => void>();
window.addEventListener("popstate", () => {
  resolveAlias();
  listeners.forEach((l) => l());
});

// sessionStorage key: the /files?s=&p=&f= link this app is about to open (pages/Files.tsx opens the file in the
// reader only for that exact link, never for one that came from outside).
export const FILES_OPEN = "files-open";

export function navigate(path: string) {
  if (path === location.pathname) return;
  history.pushState(null, "", path);
  resolveAlias();
  window.scrollTo({ top: 0 });
  listeners.forEach((l) => l());
}

export function usePage(): Page {
  const path = useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => location.pathname,
  );
  return PAGES.find((p) => p.path === path) ?? PAGES[0];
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
