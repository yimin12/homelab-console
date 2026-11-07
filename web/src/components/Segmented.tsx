// Segmented control (like "Weights / Rules" in the reference): the selected pill slides between
// options with a spring.
import { motion } from "motion/react";
import { spring } from "../lib/motion";

export function Segmented<T extends string>({ id, value, options, onChange }: {
  id: string; value: T; options: { value: T; label: string; count?: number }[]; onChange: (v: T) => void;
}) {
  return (
    <div className="scroll-thin flex max-w-full gap-1 overflow-x-auto rounded-full border border-line bg-white/[0.03] p-1">
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            onClick={() => onChange(o.value)}
            className={`relative shrink-0 rounded-full px-3.5 py-1.5 text-[13px] transition-colors ${active ? "text-ink" : "text-muted hover:text-ink"}`}
          >
            {active && (
              <motion.span
                layoutId={`seg-${id}`}
                transition={spring.snappy}
                className="absolute inset-0 rounded-full bg-white/[0.09] shadow-[inset_0_1px_0_rgb(255_255_255/0.08)]"
              />
            )}
            <span className="relative">
              {o.label}
              {o.count !== undefined && <span className="num ml-1.5 text-[11px] text-faint">{o.count}</span>}
            </span>
          </button>
        );
      })}
    </div>
  );
}
