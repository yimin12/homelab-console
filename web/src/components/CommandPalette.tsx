// ⌘K / Ctrl+K: jump to a page or open any app. Built on cmdk (fuzzy filtering, keyboard
// navigation) inside a Radix dialog, scaled in with a spring.
import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Command } from "cmdk";
import { AnimatePresence, motion } from "motion/react";
import { spring } from "../lib/motion";
import { navigate, useVisiblePages } from "../lib/router";
import { lockAdmin, showAdminUnlock, useAdmin } from "../lib/admin";
import { useTopic } from "../lib/stream";
import type { AppsTopic } from "../lib/types";
import { IconArrow, IconSearch } from "./icons";

let openPalette: () => void = () => {};
export const showPalette = () => openPalette();

export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const apps = useTopic<AppsTopic>("apps");
  const PAGES = useVisiblePages();
  const admin = useAdmin();
  openPalette = () => setOpen(true);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const go = (fn: () => void) => {
    setOpen(false);
    fn();
  };
  const item = "flex cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 text-[14px] text-muted data-[selected=true]:bg-white/[0.07] data-[selected=true]:text-ink";

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <AnimatePresence>
        {open && (
          <Dialog.Portal forceMount>
            <Dialog.Overlay asChild forceMount>
              <motion.div className="fixed inset-0 z-50 bg-[#05030c]/80"
                initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }} />
            </Dialog.Overlay>
            <Dialog.Content asChild forceMount aria-describedby={undefined}>
              <motion.div
                className="fixed top-[max(14vh,calc(var(--safe-top)+12px))] left-1/2 z-50 w-[min(640px,calc(100vw-32px))] -translate-x-1/2"
                initial={{ opacity: 0, scale: 0.94, y: -12 }}
                animate={{ opacity: 1, scale: 1, y: 0, transition: spring.snappy }}
                exit={{ opacity: 0, scale: 0.97, y: -6, transition: { duration: 0.14 } }}
              >
                <Dialog.Title className="sr-only">搜索</Dialog.Title>
                <Command className="card overflow-hidden bg-[#140f2a]/95" loop>
                  <div className="flex items-center gap-3 border-b border-line px-4">
                    <IconSearch size={18} className="text-faint" />
                    <Command.Input autoFocus placeholder="搜应用、跳页面…"
                      className="h-14 w-full bg-transparent text-[15px] text-ink outline-none placeholder:text-faint" />
                    <kbd className="num rounded-md border border-line px-1.5 py-0.5 text-[11px] text-faint">esc</kbd>
                  </div>
                  <Command.List className="scroll-thin max-h-[52vh] overflow-y-auto p-2">
                    <Command.Empty className="px-3 py-6 text-center text-[14px] text-faint">没有匹配的结果</Command.Empty>
                    <Command.Group heading="Agents" className="[&_[cmdk-group-heading]]:label [&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2">
                      <Command.Item value="派任务 dispatch task agents 新任务" onSelect={() => go(() => { navigate("/ai/command?compose=1"); window.dispatchEvent(new Event("agents-compose")); })} className={item}>
                        <span className="num w-14 text-[12px] text-violet">agents</span>派任务给 Agents
                      </Command.Item>
                    </Command.Group>
                    {admin.eligible && admin.gate && (
                      <Command.Group heading="管理员" className="[&_[cmdk-group-heading]]:label [&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2">
                        <Command.Item value="admin 管理员模式 解锁 退出 lock unlock" className={item}
                          onSelect={() => go(() => (admin.unlocked ? void lockAdmin().then((e) => e || navigate("/")) : showAdminUnlock()))}>
                          <span className="num w-14 text-[12px] text-violet">admin</span>{admin.unlocked ? "退出管理员模式" : "进入管理员模式"}
                        </Command.Item>
                      </Command.Group>
                    )}
                    <Command.Group heading="页面" className="[&_[cmdk-group-heading]]:label [&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2">
                      {PAGES.map((p) => (
                        <Command.Item key={p.id} value={`page ${p.label} ${p.short}`} onSelect={() => go(() => navigate(p.path))} className={item}>
                          <span className="num w-14 text-[12px] text-violet">~/{p.short === "~" ? "" : p.short}</span>
                          {p.label}
                        </Command.Item>
                      ))}
                    </Command.Group>
                    <Command.Group heading="应用" className="[&_[cmdk-group-heading]]:label [&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2">
                      {(apps?.apps ?? []).map((a) => (
                        <Command.Item key={a.id} value={`${a.name} ${a.title} ${a.desc} ${a.href}`}
                          onSelect={() => go(() => window.open(a.href, "_blank", "noopener"))} className={item}>
                          <img src={a.icon} alt="" className="h-6 w-6 rounded-md object-contain" />
                          <span className="text-ink">{a.name}</span>
                          <span className="truncate text-[12px] text-faint">{a.title}</span>
                          <span className={`ml-auto h-1.5 w-1.5 shrink-0 rounded-full ${a.status ? (a.status.up ? "bg-green" : "bg-red") : "bg-faint"}`} />
                          <IconArrow size={14} className="shrink-0 text-faint" />
                        </Command.Item>
                      ))}
                    </Command.Group>
                  </Command.List>
                </Command>
              </motion.div>
            </Dialog.Content>
          </Dialog.Portal>
        )}
      </AnimatePresence>
    </Dialog.Root>
  );
}
