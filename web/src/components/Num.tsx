// Numbers that roll to their new value with a spring (and roll up from zero when they first appear),
// and clock digits that slide like a flip counter.
import { useEffect } from "react";
import { motion, useReducedMotion, useSpring, useTransform } from "motion/react";

export function Num({ value, format = (v) => Math.round(v).toString(), className = "" }: {
  value: number; format?: (v: number) => string; className?: string;
}) {
  const reduced = useReducedMotion();
  const mv = useSpring(0, { stiffness: 90, damping: 18, mass: 0.9 });
  useEffect(() => {
    const v = Number.isFinite(value) ? value : 0;
    // With reduced motion the number is simply shown, not rolled.
    if (reduced) mv.jump(v);
    else mv.set(v);
  }, [mv, value, reduced]);
  const text = useTransform(mv, format);
  return <motion.span className={`num ${className}`}>{text}</motion.span>;
}

// Odometer digits: each slot is a 0–9 strip that slides to the current digit with a spring, so a
// change can never reflow the line (unlike swapping elements in and out).
export function Digits({ text, className = "" }: { text: string; className?: string }) {
  return (
    <span className={`num inline-flex leading-none ${className}`}>
      <span className="sr-only">{text}</span>
      {text.split("").map((ch, i) =>
        /\d/.test(ch) ? (
          <span key={i} aria-hidden="true" className="relative inline-block h-[1em] w-[0.62em] overflow-hidden">
            <motion.span
              className="absolute top-0 left-0 flex w-full flex-col items-center"
              initial={false}
              animate={{ y: `${-Number(ch) * 10}%` }}
              transition={{ type: "spring", stiffness: 260, damping: 24 }}
            >
              {"0123456789".split("").map((d) => <span key={d} className="h-[1em]">{d}</span>)}
            </motion.span>
          </span>
        ) : (
          <span key={i} aria-hidden="true" className="inline-block w-[0.36em] text-center">{ch}</span>
        ),
      )}
    </span>
  );
}
