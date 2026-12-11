// The dashboard card. Rises in with its page (CSS, see .rise), lifts under the pointer (CSS, see
// .lift) and, when it has a detail view, opens a large sheet. Esc, the close button, a click outside
// or (on touch) a downward swipe closes it again. The card stays a region (screen readers read its
// numbers); its label chip is the real button that opens the sheet, so Tab and Enter reach it too,
// and a click anywhere on the card does the same for the mouse. Only expandable cards lift.
//
// Nothing here runs per frame in JS: no layoutId (Motion would measure the card's layout on every
// render, and live data re-renders cards every few seconds) and no pointer spotlight.
import { Boundary } from "./Boundary";
import { useRef, useState, type ReactNode } from "react";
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
  const chip = useRef<HTMLButtonElement>(null);
  return (
    <>
      <section
        data-card={id}
        aria-label={label}
        // A click on a control inside the card (a segmented button, a link) is that control's, not
        // a request for the detail sheet.
        onClick={expandable ? (e) => {
          if (!(e.target as HTMLElement).closest("button, a, input, textarea, select, [role=slider]")) setOpen(true);
        } : undefined}
        className={`card mt-2 flex min-w-0 flex-col gap-3 p-5 pt-6 ${expandable ? "lift cursor-pointer" : ""} ${className}`}
      >
        {expandable ? (
          <button ref={chip} type="button" className="chip chip-btn" aria-haspopup="dialog" aria-label={`${label}：展开详情`}
            onClick={(e) => { e.stopPropagation(); setOpen(true); }}>
            {label} <span aria-hidden>↗</span>
          </button>
        ) : (
          <span className="chip">{label}</span>
        )}
        {aside && <header className="-mt-2 flex items-center justify-end gap-3">{aside}</header>}
        <Boundary label={label}>{children}</Boundary>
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
                <div className="safe-pad pointer-events-none fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:[--pad:2rem]">
                  {/* No Dialog.Trigger (the whole card opens it), so return focus to the chip by hand. */}
                  <Dialog.Content asChild forceMount aria-describedby={undefined}
                    onCloseAutoFocus={(e) => { e.preventDefault(); chip.current?.focus({ preventScroll: true }); }}>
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
                      <div tabIndex={0} role="region" aria-label={detailTitle ?? label} className="scroll-thin overflow-y-auto overscroll-contain px-6 pt-3 pb-7">{detail}</div>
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
