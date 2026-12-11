import type { KeyboardEvent } from "react";
import { followRoute, navigate, tabPath, type Page } from "../lib/router";
import type { Tab } from "../lib/tabs";

export function PageTabs({ page, tabs, active }: { page: Page; tabs: readonly Tab[]; active: string }) {
  function onKeyDown(event: KeyboardEvent<HTMLAnchorElement>, index: number) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const last = tabs.length - 1;
    const next = {
      ArrowLeft: index === 0 ? last : index - 1,
      ArrowRight: index === last ? 0 : index + 1,
      Home: 0,
      End: last,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const [id] = tabs[next];
    document.getElementById(`tab-${id}`)?.focus();
    navigate(tabPath(page, id));
  }

  return (
    <div role="tablist" aria-label={page.label}
      className="scroll-thin mb-3 flex max-w-full w-fit gap-1 overflow-x-auto rounded-lg border border-line bg-[#0c0919] p-1">
      {tabs.map(([id, label], index) => {
        const selected = id === active;
        return (
          <a key={id} id={`tab-${id}`} href={tabPath(page, id)} role="tab" aria-selected={selected}
            aria-controls={selected ? "route-panel" : undefined} tabIndex={selected ? 0 : -1}
            onClick={followRoute} onKeyDown={(event) => onKeyDown(event, index)}
            className={`shrink-0 rounded-md px-3 py-1.5 max-md:py-2 text-[13px] whitespace-nowrap focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-violet ${selected ? "bg-violet/25 text-ink" : "text-muted hover:text-ink"}`}>
            {label}
          </a>
        );
      })}
    </div>
  );
}
