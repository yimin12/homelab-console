// A handful of pages do not need a router library: the path lives in the History API.
import { useSyncExternalStore } from "react";

export type Page = { id: "home" | "res" | "files" | "cards" | "infra" | "ai" | "agents"; path: string; label: string; short: string };
export const PAGES: Page[] = [
  { id: "home", path: "/", label: "首页", short: "~" },
  { id: "res", path: "/resources", label: "资源", short: "res" },
  { id: "files", path: "/files", label: "文件", short: "files" },
  { id: "cards", path: "/cards", label: "信用卡", short: "cards" },
  { id: "infra", path: "/infra", label: "基础设施", short: "infra" },
  { id: "ai", path: "/ai", label: "AI · 开发", short: "ai" },
  { id: "agents", path: "/agents", label: "Agents", short: "agents" },
];

const listeners = new Set<() => void>();
window.addEventListener("popstate", () => listeners.forEach((l) => l()));

export function navigate(path: string) {
  if (path === location.pathname) return;
  history.pushState(null, "", path);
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
