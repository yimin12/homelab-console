// The dashboard card. Rises in with its page, lifts under the pointer (with a spotlight that follows
// it), and — when it has a detail view — expands into a large sheet with a shared-element spring:
// the card itself grows into the sheet. Esc, the close button, a click outside or (on touch) a
// downward swipe closes it again.
import { useState, type PointerEvent, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AnimatePresence, motion } from "motion/react";
import { rise, spring } from "../lib/motion";
import { IconClose } from "./icons";

export function spotlight(e: PointerEvent<HTMLElement>) {
  const r = e.currentTarget.getBoundingClientRect();
  e.currentTarget.style.setProperty("--mx", `${e.clientX - r.left}px`);
  e.currentTarget.style.setProperty("--my", `${e.clientY - r.top}px`);
}

type Props = {
  id: string;
  label: string;          // mono label, e.g. "weather // lisbon"
  aside?: ReactNode;      // right side of the header
  className?: string;
  children: ReactNode;
  detail?: ReactNode;     // content of the expanded sheet
  detailTitle?: string;
};

export function Card({ id, label, aside, className = "", children, detail, detailTitle }: Props) {
  const [open, setOpen] = useState(false);
  const expandable = Boolean(detail);
  return (
    <>
      <motion.section
        layoutId={expandable ? `card-${id}` : undefined}
        variants={rise}
        whileHover={{ y: -4, transition: spring.snappy }}
        whileTap={expandable ? { scale: 0.985, transition: spring.snappy } : undefined}
        onPointerMove={spotlight}
        onClick={expandable ? () => setOpen(true) : undefined}
        className={`card mt-2 flex min-w-0 flex-col gap-3 p-5 pt-6 ${expandable ? "cursor-pointer" : ""} ${className}`}
        style={{ borderRadius: 16 }}
      >
        <span className="chip">{label}</span>
        {aside && <header className="-mt-2 flex items-center justify-end gap-3">{aside}</header>}
        {children}
      </motion.section>
      {expandable && (
        <Dialog.Root open={open} onOpenChange={setOpen}>
          <AnimatePresence>
            {open && (
              <Dialog.Portal forceMount>
                <Dialog.Overlay asChild forceMount>
                  <motion.div
                    className="fixed inset-0 z-40 bg-[#07050f]/70 backdrop-blur-sm"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.25 }}
                  />
                </Dialog.Overlay>
                <div className="pointer-events-none fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-8">
                  <Dialog.Content asChild forceMount aria-describedby={undefined}>
                    <motion.div
                      layoutId={`card-${id}`}
                      transition={spring.layout}
                      drag="y"
                      dragConstraints={{ top: 0, bottom: 0 }}
                      dragElastic={{ top: 0, bottom: 0.6 }}
                      onDragEnd={(_, info) => {
                        if (info.offset.y > 120 || info.velocity.y > 700) setOpen(false);
                      }}
                      className="card pointer-events-auto flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden bg-[#140f2a]/95"
                      style={{ borderRadius: 20 }}
                    >
                      <div className="flex items-center justify-between px-6 pt-5">
                        <Dialog.Title className="label">{detailTitle ?? label}</Dialog.Title>
                        <Dialog.Close className="rounded-full p-2 text-muted transition hover:bg-white/5 hover:text-ink">
                          <IconClose size={18} />
                        </Dialog.Close>
                      </div>
                      <motion.div
                        className="scroll-thin overflow-y-auto px-6 pt-3 pb-7"
                        initial={{ opacity: 0, y: 12 }}
                        animate={{ opacity: 1, y: 0, transition: { ...spring.soft, delay: 0.08 } }}
                        exit={{ opacity: 0, transition: { duration: 0.12 } }}
                      >
                        {detail}
                      </motion.div>
                    </motion.div>
                  </Dialog.Content>
                </div>
              </Dialog.Portal>
            )}
          </AnimatePresence>
        </Dialog.Root>
      )}
    </>
  );
}
