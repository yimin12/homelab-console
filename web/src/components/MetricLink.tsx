import { followRoute } from "../lib/router";

export function MetricLink({ href, label, value, unit, tone = "text-violet" }: {
  href: string; label: string; value: string; unit: string; tone?: string;
}) {
  return (
    <a href={href} onClick={followRoute} className="card lift flex min-w-0 flex-col gap-0.5 px-2.5 py-2 sm:px-4">
      <span className="text-[11px] text-muted">{label} <span aria-hidden>↗</span></span>
      <span className={`num break-words text-[14px] font-semibold sm:text-[18px] ${tone}`}>{value}</span>
      <span className="text-[11px] text-faint">{unit}</span>
    </a>
  );
}
