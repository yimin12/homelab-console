// Spring presets used everywhere, so the whole UI moves with one character.
import type { Transition, Variants } from "motion/react";

export const spring = {
  snappy: { type: "spring", stiffness: 520, damping: 34, mass: 0.8 } as Transition,
  soft: { type: "spring", stiffness: 210, damping: 26 } as Transition,
  bouncy: { type: "spring", stiffness: 380, damping: 18 } as Transition,
  layout: { type: "spring", stiffness: 340, damping: 32 } as Transition,
};

// Cards rise one after another when a page opens.
export const stagger: Variants = {
  hidden: {},
  show: { transition: { staggerChildren: 0.05, delayChildren: 0.04 } },
};
export const rise: Variants = {
  hidden: { opacity: 0, y: 26, scale: 0.97 },
  show: { opacity: 1, y: 0, scale: 1, transition: spring.soft },
};
