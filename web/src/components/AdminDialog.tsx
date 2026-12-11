// Admin mode: the password dialog that unlocks the financial pages, and the sidebar button that
// opens it (or locks again). No username: the Authentik login already says who is asking.
import { useEffect, useState, type FormEvent } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AnimatePresence, motion } from "motion/react";
import { spring } from "../lib/motion";
import { ADMIN_EVENT, lockAdmin, showAdminUnlock, unlockAdmin, useAdmin } from "../lib/admin";
import { navigate, usePage } from "../lib/router";
import { IconLock, IconUnlock } from "./icons";

export function AdminDialog() {
  const [open, setOpen] = useState(false);
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const show = () => {
      setPw("");
      setErr(null);
      setOpen(true);
    };
    window.addEventListener(ADMIN_EVENT, show);
    return () => window.removeEventListener(ADMIN_EVENT, show);
  }, []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !pw) return;
    setBusy(true);
    const msg = await unlockAdmin(pw);
    setBusy(false);
    setPw("");
    if (msg) setErr(msg);
    else setOpen(false);
  };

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
                className="fixed top-[max(22vh,calc(var(--safe-top)+12px))] left-1/2 z-50 w-[min(400px,calc(100vw-32px))] -translate-x-1/2"
                initial={{ opacity: 0, scale: 0.94, y: -12 }}
                animate={{ opacity: 1, scale: 1, y: 0, transition: spring.snappy }}
                exit={{ opacity: 0, scale: 0.97, y: -6, transition: { duration: 0.14 } }}
              >
                <form onSubmit={submit} className="card flex flex-col gap-4 bg-[#140f2a]/95 p-5">
                  <Dialog.Title className="flex items-center gap-2 text-[15px] font-semibold text-ink">
                    <IconLock size={18} className="text-violet" />管理员模式
                  </Dialog.Title>
                  <p className="text-[12.5px] text-muted">信用卡、Financial Brain 这些财务信息只在管理员模式下显示。</p>
                  <input type="password" autoFocus autoComplete="current-password" aria-label="管理员密码" placeholder="管理员密码"
                    value={pw} onChange={(e) => setPw(e.target.value)}
                    className="h-11 rounded-md border border-line bg-white/[0.04] px-3 text-[14px] text-ink outline-none placeholder:text-faint focus:border-violet/60" />
                  {err && <span role="alert" className="text-[12.5px] text-red">{err}</span>}
                  <div className="flex justify-end gap-2">
                    <Dialog.Close className="rounded-md px-3 py-1.5 text-[13px] text-muted hover:bg-white/5 hover:text-ink">取消</Dialog.Close>
                    <button type="submit" disabled={busy || !pw}
                      className="rounded-md bg-violet/80 px-4 py-1.5 text-[13px] font-semibold text-[#0b0817] hover:bg-violet disabled:opacity-40">
                      {busy ? "验证中…" : "解锁"}
                    </button>
                  </div>
                </form>
              </motion.div>
            </Dialog.Content>
          </Dialog.Portal>
        )}
      </AnimatePresence>
    </Dialog.Root>
  );
}

// Sidebar button: unlock, or lock again. Hidden for users who cannot be admins, and when the gate
// is off on the server (then there is nothing to unlock).
export function AdminButton({ collapsed }: { collapsed: boolean }) {
  const admin = useAdmin();
  const page = usePage();
  const [err, setErr] = useState<string | null>(null);
  if (!admin.eligible || !admin.gate) return null;
  const onClick = async () => {
    if (!admin.unlocked) return showAdminUnlock();
    const msg = await lockAdmin();
    setErr(msg);
    if (!msg && page.admin) navigate("/");
  };
  const Icon = admin.unlocked ? IconUnlock : IconLock;
  return (
    <button onClick={onClick} title={err ?? (admin.unlocked ? "退出管理员模式" : "进入管理员模式")}
      className={`flex h-9 items-center gap-3 rounded-md px-3 transition-colors hover:bg-white/5 ${admin.unlocked ? "text-amber hover:text-amber" : "text-faint hover:text-ink"}`}>
      <Icon size={18} className="shrink-0" />
      {!collapsed && <span className="text-[12px] whitespace-nowrap">{err ?? (admin.unlocked ? "管理员模式 · 退出" : "管理员模式")}</span>}
    </button>
  );
}

// What a financial page shows when admin mode is locked: nothing of the data, one way in.
export function AdminLocked() {
  const admin = useAdmin();
  if (!admin.known) return <div className="card mt-2 min-h-[220px]" aria-busy />;
  return (
    <div className="card mt-2 flex flex-col items-center gap-4 px-6 py-16 text-center">
      <IconLock size={28} className="text-violet" />
      <span className="num text-[13px] text-muted">$ 这一页只在管理员模式下显示</span>
      {admin.eligible ? (
        <button onClick={showAdminUnlock}
          className="rounded-md border border-violet/40 px-4 py-1.5 text-[13px] text-violet hover:bg-violet/10">进入管理员模式</button>
      ) : (
        <span className="text-[12px] text-faint">需要管理员账号</span>
      )}
    </div>
  );
}
