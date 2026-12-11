// Admin mode: the passkey / password dialog that unlocks the financial pages, and the sidebar button that
// opens it (or locks again). No username: the Authentik login already says who is asking.
import { useEffect, useRef, useState, type FormEvent } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AnimatePresence, motion } from "motion/react";
import { spring } from "../lib/motion";
import {
  ADMIN_EVENT, addPasskey, lockAdmin, passkeyOptions, passkeySupported, preparePasskey, showAdminUnlock, unlockAdmin,
  unlockWithPasskey, useAdmin, type PasskeyLookup,
} from "../lib/admin";
import { navigate, usePage } from "../lib/router";
import { IconLock, IconUnlock } from "./icons";

export function AdminDialog() {
  const admin = useAdmin();
  const [open, setOpen] = useState(false);
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [passkey, setPasskey] = useState<PublicKeyCredentialRequestOptionsJSON | null>(null);
  const [choice, setChoice] = useState<boolean | null>(null); // the "add a passkey" box, once ticked or unticked
  const [none, setNone] = useState(false); // this user has no passkey: the box starts ticked
  const [adding, setAdding] = useState<PublicKeyCredentialCreationOptionsJSON | null>(null); // second step
  const sheet = useRef<AbortController | null>(null); // the browser's passkey sheet, while it is open
  const round = useRef(0); // answers that arrive after the dialog closed or reopened are dropped
  const lookup = useRef<Promise<PasskeyLookup>>(Promise.resolve({ options: null }));
  const touched = useRef(false); // the user started on the password: do not open the sheet over it
  const add = choice ?? none;

  const close = () => {
    round.current++;
    sheet.current?.abort();
    setOpen(false);
  };

  const signIn = async (options: PublicKeyCredentialRequestOptionsJSON) => {
    const mine = round.current;
    sheet.current?.abort();
    const ctl = (sheet.current = new AbortController());
    setErr(null);
    const msg = await unlockWithPasskey(options, ctl.signal);
    if (mine !== round.current) return;
    if (msg === null) return close(); // whichever click it was: the server has unlocked
    if (!msg || ctl !== sheet.current) return; // dismissed: the same options still work for the button
    setErr(msg);
    const next = await passkeyOptions(); // that challenge is spent
    if (mine === round.current && next.options) setPasskey(next.options); // a failed refetch keeps the old ones
  };

  useEffect(() => {
    const show = async () => {
      const mine = ++round.current;
      sheet.current?.abort();
      touched.current = false;
      setPw("");
      setErr(null);
      setBusy(false);
      setPasskey(null);
      setAdding(null);
      setChoice(null);
      setNone(false);
      setOpen(true);
      const supported = passkeySupported();
      lookup.current = supported ? passkeyOptions() : Promise.resolve({ options: null });
      const { options, error } = await lookup.current;
      if (mine !== round.current) return;
      setPasskey(options);
      setNone(supported && !options && !error);
      if (touched.current) return;
      if (options) signIn(options); // ask at once: one touch, nothing to type
      else if (error) setErr(error);
    };
    window.addEventListener(ADMIN_EVENT, show);
    return () => window.removeEventListener(ADMIN_EVENT, show);
  }, []);

  // A challenge lasts 5 minutes: keep the button's options fresh while the dialog stays open.
  useEffect(() => {
    if (!open || !passkey) return;
    const mine = round.current;
    const timer = window.setTimeout(async () => {
      const next = await passkeyOptions();
      if (mine === round.current && next.options) setPasskey(next.options);
    }, 240_000);
    return () => window.clearTimeout(timer);
  }, [open, passkey]);

  // Unlocked, but no passkey was added: back to the password, which gets new options.
  const retry = (reason: string) => {
    setAdding(null);
    setChoice(true);
    setErr(`已经解锁，但 passkey 没添加成功：${reason}。再输一次密码可以重试。`);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !pw) return;
    const mine = round.current;
    touched.current = true;
    sheet.current?.abort();
    setBusy(true);
    setErr(null);
    const msg = await unlockAdmin(pw);
    // Fetched now, so that the button of the second step opens the browser's sheet at once.
    let next: Awaited<ReturnType<typeof preparePasskey>> | null = null;
    if (!msg && passkeySupported()) {
      const wanted = choice ?? (await lookup.current.then((found) => !found.options && !found.error));
      if (wanted && mine === round.current) next = await preparePasskey(pw);
    }
    if (mine !== round.current) return;
    setBusy(false);
    setPw("");
    if (msg) setErr(msg);
    else if (next?.options) setAdding(next.options);
    else if (next?.error) retry(next.error);
    else close();
  };

  const enroll = async () => {
    if (busy || !adding) return;
    const mine = round.current;
    const ctl = (sheet.current = new AbortController()); // closing the dialog cancels the browser's sheet
    setBusy(true);
    setErr(null);
    const failed = await addPasskey(adding, ctl.signal);
    if (mine !== round.current) return;
    setBusy(false);
    if (!failed) close();
    else if (failed.spent) retry(failed.error);
    else setErr(failed.error);
  };

  const primary = "rounded-md bg-violet/80 px-4 py-1.5 text-[13px] font-semibold text-[#0b0817] hover:bg-violet disabled:opacity-40";
  const secondary = "rounded-md px-3 py-1.5 text-[13px] text-muted hover:bg-white/5 hover:text-ink";

  return (
    <Dialog.Root open={open} onOpenChange={(o) => !o && close()}>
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
                    <IconLock size={18} className="text-violet" />{adding ? "添加 passkey" : "管理员模式"}
                  </Dialog.Title>
                  {adding ? (
                    <>
                      <p className="text-[12.5px] text-muted">已经解锁。添加一个 passkey（可以存进 Google 密码管理器），下次不用输密码。</p>
                      {err && <span role="alert" className="text-[12.5px] text-red">{err}</span>}
                      <div className="flex justify-end gap-2">
                        <Dialog.Close className={secondary}>以后再说</Dialog.Close>
                        <button type="button" autoFocus onClick={enroll} disabled={busy} className={primary}>{busy ? "添加中…" : "添加"}</button>
                      </div>
                    </>
                  ) : (
                    <>
                      <p className="text-[12.5px] text-muted">信用卡、Financial Brain 这些财务信息只在管理员模式下显示。</p>
                      {passkey && (
                        <button type="button" onClick={() => signIn(passkey)} disabled={busy} className={`h-11 ${primary}`}>用 passkey 解锁</button>
                      )}
                      <input type="password" autoFocus autoComplete="current-password" aria-label="管理员密码" placeholder={passkey ? "或者输入管理员密码" : "管理员密码"}
                        value={pw} onChange={(e) => { touched.current = true; setPw(e.target.value); }}
                        className="h-11 rounded-md border border-line bg-white/[0.04] px-3 text-[14px] text-ink outline-none placeholder:text-faint focus:border-violet/60" />
                      {passkeySupported() && (
                        <label className="flex items-center gap-2 text-[12.5px] text-muted">
                          <input type="checkbox" checked={add} disabled={busy} onChange={(e) => { touched.current = true; setChoice(e.target.checked); }} className="accent-violet" />
                          解锁后添加 passkey
                        </label>
                      )}
                      {err && <span role="alert" className="text-[12.5px] text-red">{err}</span>}
                      <div className="flex justify-end gap-2">
                        <Dialog.Close className={secondary}>{admin.unlocked ? "关闭" : "取消"}</Dialog.Close>
                        <button type="submit" disabled={busy || !pw} className={primary}>{busy ? "验证中…" : "解锁"}</button>
                      </div>
                    </>
                  )}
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
