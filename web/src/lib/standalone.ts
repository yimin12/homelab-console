// Home Screen app (iOS "Add to Home Screen", display: standalone). The window has no address bar
// and no back button, so a plain link to another site would replace the dashboard with that site and
// leave no way back but closing the app. Links that already open a new window (target="_blank") go
// to Safari's sheet on their own; this sends the remaining cross-origin http(s) links the same way.
// Same-origin links, downloads, other schemes (obsidian://) and clicks a handler already took over
// (defaultPrevented: the router's links) are left alone.
export const standalone =
  typeof window !== "undefined" &&
  (window.matchMedia?.("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true);

export function externalTarget(a: HTMLAnchorElement, here: string): string | null {
  if (a.target || a.hasAttribute("download")) return null;
  let url: URL;
  try {
    url = new URL(a.href, here);
  } catch {
    return null;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null;
  return url.origin === new URL(here).origin ? null : url.href;
}

if (standalone) {
  // Bubble phase on document: runs after React's own handlers, so defaultPrevented is meaningful.
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = (e.target as Element | null)?.closest?.("a[href]");
    if (!(a instanceof HTMLAnchorElement)) return;
    const href = externalTarget(a, location.href);
    if (!href) return;
    e.preventDefault();
    window.open(href, "_blank", "noopener");
  });
}
