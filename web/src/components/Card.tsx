// The dashboard card. Rises in with its page (CSS, see .rise), lifts under the pointer (CSS, see
// .lift) and, when it has a detail view, opens a large sheet. Esc, the close button, a click outside
// or (on touch) a downward swipe closes it again. Expandable cards are buttons, so Tab and
// Enter/Space reach the detail view too.
//
// Nothing here runs per frame in JS: no layoutId (Motion would measure the card's layout on every
// render, and live data re-renders cards every few seconds) and no pointer spotlight.
import { useState, type KeyboardEvent, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AnimatePresence, motion } from "motion/react";
import { spring } from "../lib/motion";
import { IconClose } from "./icons";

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
  const onKey = (e: KeyboardEvent) => {
    if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      setOpen(true);
    }
  };
  return (
    <>
      <section
        data-card={id}
        role={expandable ? "button" : undefined}
        tabIndex={expandable ? 0 : undefined}
        aria-haspopup={expandable ? "dialog" : undefined}
        aria-label={expandable ? `${label}，展开详情` : undefined}
        onClick={expandable ? () => setOpen(true) : undefined}
        onKeyDown={expandable ? onKey : undefined}
        className={`card lift mt-2 flex min-w-0 flex-col gap-3 p-5 pt-6 ${expandable ? "cursor-pointer" : ""} ${className}`}
      >
        <span className="chip">{label}</span>
        {aside && <header className="-mt-2 flex items-center justify-end gap-3">{aside}</header>}
        {children}
      </section>
      {expandable && (
        <Dialog.Root open={open} onOpenChange={setOpen}>
          <AnimatePresence>
            {open && (
              <Dialog.Portal forceMount>
                <Dialog.Overlay asChild forceMount>
                  {/* Opaque dim instead of a backdrop blur: blur would be recomputed every frame of the
                      sheet's spring. */}
                  <motion.div
                    className="fixed inset-0 z-40 bg-[#05030c]/80"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.18 }}
                  />
                </Dialog.Overlay>
                <div className="pointer-events-none fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-8">
                  <Dialog.Content asChild forceMount aria-describedby={undefined}>
                    <motion.div
                      initial={{ opacity: 0, y: 24, scale: 0.97 }}
                      animate={{ opacity: 1, y: 0, scale: 1, transition: spring.snappy }}
                      exit={{ opacity: 0, y: 12, scale: 0.98, transition: { duration: 0.14 } }}
                      drag="y"
                      dragConstraints={{ top: 0, bottom: 0 }}
                      dragElastic={{ top: 0, bottom: 0.6 }}
                      onDragEnd={(_, info) => {
                        if (info.offset.y > 120 || info.velocity.y > 700) setOpen(false);
                      }}
                      className="card pointer-events-auto flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden bg-[#140f2a]"
                    >
                      <div className="flex items-center justify-between px-6 pt-5">
                        <Dialog.Title className="label">{detailTitle ?? label}</Dialog.Title>
                        <Dialog.Close className="flex items-center gap-2 rounded-md p-2 text-muted transition-colors hover:bg-white/5 hover:text-ink">
                          <kbd className="key">esc</kbd>
                          <IconClose size={18} />
                        </Dialog.Close>
                      </div>
                      <div className="scroll-thin overflow-y-auto overscroll-contain px-6 pt-3 pb-7">{detail}</div>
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
