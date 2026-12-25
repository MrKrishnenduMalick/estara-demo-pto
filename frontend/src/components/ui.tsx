"use client";
import { X } from "lucide-react";
import Link from "next/link";
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { words } from "@/lib/format";

export const cx = (...a: (string | false | null | undefined)[]) => a.filter(Boolean).join(" ");

const STYLE = {
  main: "bg-pine text-white hover:bg-pine-deep", plain: "bg-card text-ink border border-line hover:bg-wash",
  quiet: "text-ink hover:bg-wash", danger: "bg-card text-brick border border-line hover:bg-rose",
};
export function Button({ kind = "plain", small, className, ...p }: React.ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof STYLE; small?: boolean }) {
  return <button type="button" {...p} className={cx("inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium transition-colors disabled:opacity-50", small ? "px-2.5 py-1 text-sm" : "px-3.5 py-2", STYLE[kind], className)} />;
}
/** Runs an action once at a time and shows its error in plain words. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const run = useCallback(async <T,>(fn: () => Promise<T>, done?: string): Promise<T | undefined> => {
    setBusy(true);
    try { const r = await fn(); if (done) toast(done); return r; } catch (e) { toast(e instanceof Error ? e.message : "Something went wrong", true); return undefined; } finally { setBusy(false); }
  }, [toast]);
  return { busy, run };
}

const Toast = createContext<(m: string, bad?: boolean) => void>(() => {});
export const useToast = () => useContext(Toast);
export function Toasts({ children }: { children: React.ReactNode }) {
  const [items, set] = useState<{ id: number; m: string; bad?: boolean }[]>([]);
  const add = useCallback((m: string, bad?: boolean) => {
    const id = Date.now() + Math.random();
    set((x) => [...x.slice(-2), { id, m, bad }]);
    setTimeout(() => set((x) => x.filter((i) => i.id !== id)), bad ? 9000 : 4000);
  }, []);
  return <Toast.Provider value={add}>{children}
    <div role="status" aria-live="polite" className="fixed bottom-4 right-4 left-4 sm:left-auto z-[70] flex flex-col gap-2 sm:max-w-sm">
      {items.map((i) => <div key={i.id} className={cx("rounded-xl border px-4 py-3 shadow-lg", i.bad ? "bg-rose border-brick/30 text-brick" : "bg-ink border-ink text-white")}>{i.m}</div>)}
    </div></Toast.Provider>;
}

export function Card({ title, action, children, className, flush }: { title?: React.ReactNode; action?: React.ReactNode; children: React.ReactNode; className?: string; flush?: boolean }) {
  return <section className={cx("rounded-2xl border border-line bg-card min-w-0", className)}>
    {(title || action) && <header className="flex flex-wrap items-center justify-between gap-2 px-5 pt-4 pb-1"><h2>{title}</h2>{action}</header>}
    <div className={flush ? "pt-2" : "px-5 pt-3 pb-5"}>{children}</div>
  </section>;
}
export function Page({ title, lead, action, children }: { title: React.ReactNode; lead?: React.ReactNode; action?: React.ReactNode; children: React.ReactNode }) {
  return <div className="mx-auto max-w-[1280px] space-y-5 px-4 py-6 sm:px-8 sm:py-8">
    <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3"><div className="min-w-0"><h1>{title}</h1>{lead && <p className="mt-1 max-w-[70ch] text-soft">{lead}</p>}</div>{action && <div className="flex flex-wrap gap-2">{action}</div>}</header>
    {children}
  </div>;
}

const TONE: Record<string, string> = Object.fromEntries([
  ["bg-mint text-pine-deep", "active ok verified confirmed completed connected won done sent delivered published converted succeeded in_progress paid qualified available running"],
  ["bg-sand text-ochre", "requested reschedule_requested pending needs_review processing cooling warm trial past_due transferring ringing queued held paused untested callback partial unknown untested blocked created"],
  ["bg-rose text-brick", "failed rejected error invalid quota failing no_show no_answer busy lost outdated suspended hot overdue"],
  ["bg-haze text-sky", "open new cold draft inbound outbound"],
].flatMap(([c, l]) => l!.split(" ").map((k) => [k, c!])));
export function Badge({ children, tone }: { children: string; tone?: string }) {
  return <span className={cx("inline-block rounded-md px-2 py-0.5 text-[13px] font-medium whitespace-nowrap", tone ?? TONE[children] ?? "bg-wash text-soft")}>{words(children)}</span>;
}
export function Empty({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return <div className="px-6 py-10 text-center"><p className="font-semibold">{title}</p>{children && <p className="mx-auto mt-1 max-w-[52ch] text-soft">{children}</p>}{action && <div className="mt-4">{action}</div>}</div>;
}
export const Loading = () => <div role="status" aria-label="Loading" className="space-y-2.5 p-5">{[70, 92, 58].map((w) => <div key={w} className="h-4 animate-pulse rounded bg-wash" style={{ width: `${w}%` }} />)}</div>;
export function Failed({ error, retry }: { error: ApiError | Error; retry?: () => void }) {
  return <Empty title={error instanceof ApiError && error.status === 403 ? "You don't have access to this" : "This could not be loaded"} action={retry && <Button onClick={retry}>Try again</Button>}>{error.message}</Empty>;
}
export function Load<T>({ q, children }: { q: { data?: T; error?: ApiError; loading: boolean; reload: () => void }; children: (d: T) => React.ReactNode }) {
  if (q.data !== undefined) return <>{children(q.data)}</>;
  return q.error ? <Failed error={q.error} retry={q.reload} /> : <Loading />;
}

export function Table({ head, children, empty }: { head: (string | { label: string; right?: boolean })[]; children: React.ReactNode; empty?: boolean }) {
  if (empty) return null;
  return <div className="overflow-x-auto"><table className={cx("w-full text-left", head.length > 4 ? "max-md:min-w-[760px]" : "max-md:min-w-[480px]")}><thead><tr className="border-b border-line text-[13px] text-soft">
    {head.map((h, i) => { const x = typeof h === "string" ? { label: h } : h; return <th key={i} scope="col" className={cx("px-5 py-2.5 font-medium whitespace-nowrap", "right" in x && x.right && "text-right")}>{x.label}</th>; })}
  </tr></thead><tbody className="[&>tr]:border-b [&>tr]:border-line/70 [&>tr:last-child]:border-0 [&_td]:px-5 [&_td]:py-3 [&_td]:align-top">{children}</tbody></table></div>;
}

/** A side panel for forms and details. Escape closes it and focus stays inside. */
export function Drawer({ title, onClose, children, wide }: { title: string; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => { const d = ref.current; if (d && !d.open) { if (d.showModal) d.showModal(); else d.setAttribute("open", ""); } }, []);
  return <dialog ref={ref} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose(); }} onMouseDown={(e) => { if (e.target === ref.current) onClose(); }}
    className={cx("m-0 ml-auto h-dvh max-h-none w-full max-w-none border-l border-line bg-card p-0 text-ink shadow-2xl backdrop:bg-ink/35", wide ? "sm:w-[720px]" : "sm:w-[480px]")}>
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-line px-6 py-4"><h2 id={id}>{title}</h2><button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 hover:bg-wash"><X size={20} /></button></header>
      <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
    </div>
  </dialog>;
}
export function Label({ label, help, children, required }: { label: string; help?: React.ReactNode; children: React.ReactNode; required?: boolean }) {
  return <label className="block"><span className="mb-1 block text-sm font-medium">{label}{required && <span className="text-brick" aria-hidden> *</span>}</span>{children}{help && <span className="mt-1 block text-[13px] text-soft">{help}</span>}</label>;
}
export function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">{tabs.map(([k, l]) => <button key={k} role="tab" type="button" aria-selected={value === k} onClick={() => onChange(k)} className={cx("-mb-px whitespace-nowrap border-b-2 px-3.5 py-2.5 font-medium", value === k ? "border-pine text-pine" : "border-transparent text-soft hover:text-ink")}>{l}</button>)}</div>;
}
export function Facts({ items }: { items: [string, React.ReactNode][] }) {
  return <dl className="grid grid-cols-[minmax(110px,auto)_1fr] gap-x-5 gap-y-2.5">{items.filter(([, v]) => v != null && v !== "").map(([k, v]) => <div key={k} className="contents"><dt className="text-soft">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}</dl>;
}
export const Go = ({ href, children }: { href: string; children: React.ReactNode }) => <Link href={href} className="link">{children}</Link>;
export function Switch({ on, onChange, label, disabled }: { on: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)} className={cx("relative h-6 w-11 shrink-0 rounded-full transition-colors disabled:opacity-50", on ? "bg-pine" : "bg-soft/40")}><span className={cx("absolute top-0.5 left-0.5 size-5 rounded-full bg-white transition-transform", on && "translate-x-5")} /></button>;
}
