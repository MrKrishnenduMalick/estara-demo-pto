"use client";
import { Activity, Bell, BookOpen, Bot, Building2, CalendarDays, CheckSquare, ChevronDown, ClipboardList, Cpu, DoorOpen, Handshake, Home, KanbanSquare, LogOut, MapPin, Menu, Phone, PhoneCall, Plug, ScrollText, Send, Settings, Shield, SlidersHorizontal, UserRound, Users, UsersRound, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api, session, useApi, type Row } from "@/lib/api";
import { ago } from "@/lib/format";
import { SessionProvider, useSession } from "@/lib/session";
import { Button, cx, Label, Loading, Toasts, useAction } from "./ui";

type Item = [href: string, label: string, icon: typeof Home, perm?: string];
const NAV: [string, Item[]][] = [
  ["", [["/", "Overview", Home, "analytics.read"]]],
  ["Sales", [["/leads", "Leads", Users, "crm.read"], ["/contacts", "Contacts", UserRound, "crm.read"], ["/requirements", "Requirements", ClipboardList, "crm.read"], ["/site-visits", "Site visits", MapPin, "crm.read"], ["/pipeline", "Pipeline", KanbanSquare, "crm.read"], ["/tasks", "Tasks", CheckSquare, "crm.read"], ["/meetings", "Meetings", CalendarDays, "crm.read"], ["/follow-up", "Follow-up", Send, "crm.read"], ["/activity", "Activity", ScrollText, "crm.read"]]],
  ["Property", [["/projects", "Projects", Building2, "inventory.read"], ["/inventory", "Inventory", DoorOpen, "inventory.read"]]],
  ["Voice desk", [["/calls", "Calls", PhoneCall, "calls.read"], ["/handovers", "Handovers", Handshake, "calls.read"], ["/agents", "Voice agents", Bot, "agents.read"], ["/numbers", "Phone numbers", Phone, "calls.read"], ["/quality", "Call quality", Activity, "crm.all"]]],
  ["Knowledge", [["/knowledge", "Documents", BookOpen, "knowledge.read"], ["/knowledge/test", "Test answers", SlidersHorizontal, "knowledge.read"]]],
  ["Setup", [["/models", "AI models", Cpu, "llm.manage"], ["/integrations", "Integrations", Plug, "integrations.manage"], ["/team", "Team", UsersRound, "team.read"], ["/settings", "Settings", Settings], ["/audit", "Audit and security", Shield, "audit.read"]]],
];

export function AppShell({ children }: { children: React.ReactNode }) {
  return <Toasts><SessionProvider loading={<div className="mx-auto max-w-xl pt-24"><Loading /></div>} none={(me, reload) => <NoWorkspace me={me} reload={reload} />}><Frame>{children}</Frame></SessionProvider></Toasts>;
}

function Frame({ children }: { children: React.ReactNode }) {
  const { ws, me, can, switchTo } = useSession();
  const path = usePathname();
  const [menu, setMenu] = useState(false);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- close the menu after moving to another page
  useEffect(() => setMenu(false), [path]);
  const items = NAV.map(([g, l]) => [g, l.filter(([, , , p]) => !p || can(p))] as const).filter(([, l]) => l.length);
  const best = items.flatMap(([, l]) => l.map((x) => x[0])).filter((h) => h === "/" ? path === "/" : path === h || path.startsWith(`${h}/`)).sort((a, b) => b.length - a.length)[0];
  const nav = <nav aria-label="Main" className="flex-1 space-y-4 overflow-y-auto px-3 pb-6">{items.map(([g, l]) => <div key={g}>{g && <p className="px-2.5 pb-1 text-[13px] font-medium text-soft">{g}</p>}<ul>{l.map(([h, n, Icon]) => <li key={h}><Link href={h} aria-current={best === h ? "page" : undefined} className={cx("flex items-center gap-2.5 rounded-lg px-2.5 py-1.5", best === h ? "bg-mint font-semibold text-pine-deep" : "text-ink/85 hover:bg-wash")}><Icon size={17} aria-hidden strokeWidth={best === h ? 2.3 : 1.8} />{n}</Link></li>)}</ul></div>)}
    {me.is_platform_admin && <Link href="/platform" className="flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 hover:bg-wash"><Shield size={17} aria-hidden />Platform</Link>}</nav>;
  return <div className="lg:grid lg:grid-cols-[236px_1fr]">
    <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-card focus:p-2">Skip to content</a>
    <aside className={cx("z-40 flex h-dvh flex-col border-r border-line bg-card lg:sticky lg:top-0", menu ? "fixed inset-y-0 left-0 w-[270px] shadow-2xl" : "max-lg:hidden")}>
      <div className="flex items-center justify-between px-5 pt-5 pb-3"><Logo /><button className="lg:hidden" aria-label="Close menu" onClick={() => setMenu(false)}><X size={20} /></button></div>
      <div className="px-3 pb-4"><Switcher ws={ws} me={me} go={switchTo} /></div>{nav}
    </aside>
    {menu && <div className="fixed inset-0 z-30 bg-ink/35 lg:hidden" onClick={() => setMenu(false)} aria-hidden />}
    <div className="min-w-0">
      <header className="sticky top-0 z-20 flex items-center gap-2 border-b border-line bg-paper/95 px-4 py-2 sm:px-8"><button className="rounded-lg p-1.5 lg:hidden" aria-label="Open menu" onClick={() => setMenu(true)}><Menu size={21} /></button>
        {ws.role === "support" && <span className="rounded-md bg-sand px-2 py-0.5 text-ochre">Support view: read only</span>}
        {ws.is_demo && <span className="rounded-md bg-haze px-2 py-0.5 text-sky">Demo: all people, homes and prices are fictional</span>}
        <span className="ml-auto" /><Bells /><Account me={me} /></header>
      <main id="main">{children}</main>
    </div>
  </div>;
}
export function Logo({ large }: { large?: boolean }) {
  return <span className={cx("inline-flex items-center gap-2 font-semibold tracking-tight text-pine", large && "text-lg")}><svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden><path d="M4 20V9l8-5 8 5v11" /><path d="M9 20v-3M12 20v-7M15 20v-5" /></svg>ESTARA</span>;
}
function Switcher({ ws, me, go }: { ws: Row; me: Row; go: (id: string) => void }) {
  if (me.workspaces.length < 2) return <p className="truncate rounded-lg bg-wash px-2.5 py-2 font-semibold" title={ws.name}>{ws.name}</p>;
  return <select aria-label="Workspace" className="field font-semibold" value={ws.id} onChange={(e) => go(e.target.value)}>{me.workspaces.map((w: Row) => <option key={w.workspace_id} value={w.workspace_id}>{w.name}</option>)}</select>;
}
function Pop({ label, button, children }: { label: string; button: React.ReactNode; children: (close: () => void) => React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return <div className="relative" onKeyDown={(e) => e.key === "Escape" && setOpen(false)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}><button type="button" aria-label={label} aria-expanded={open} onClick={() => setOpen(!open)} className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 hover:bg-wash">{button}</button>{open && <div tabIndex={-1} className="absolute right-0 mt-1 w-[min(340px,90vw)] rounded-xl border border-line bg-card shadow-xl">{children(() => setOpen(false))}</div>}</div>;
}
function Bells() {
  const n = useApi("/notifications", { refreshInterval: 30000 });
  const { run } = useAction();
  return <Pop label={`Notifications, ${n.data?.unread ?? 0} unread`} button={<span className="relative"><Bell size={19} />{n.data?.unread > 0 && <span className="absolute -top-1.5 -right-2 rounded-full bg-brick px-1 text-[11px] leading-4 font-semibold text-white">{Math.min(99, n.data!.unread)}</span>}</span>}>{(close) => <>
    <div className="flex items-center justify-between border-b border-line px-4 py-2.5"><h2 className="text-[15px]">Notifications</h2>{n.data?.unread > 0 && <Button small kind="quiet" onClick={() => run(async () => { await api("POST", "/notifications/read"); await n.reload(); })}>Mark all read</Button>}</div>
    <ul className="max-h-[60vh] overflow-y-auto">{n.data?.items.length ? n.data.items.map((x: Row) => <li key={x.id} className="border-b border-line/70 last:border-0"><Link href={x.link || "#"} onClick={close} className={cx("block px-4 py-2.5 hover:bg-wash", !x.read_at && "bg-mint/40")}><span className="font-medium">{x.title}</span>{x.body && <span className="line-clamp-2 block text-soft">{x.body}</span>}<span className="block text-[13px] text-soft">{ago(x.created_at)}</span></Link></li>) : <li className="px-4 py-6 text-center text-soft">Nothing new</li>}</ul></>}</Pop>;
}
function Account({ me }: { me: Row }) {
  return <Pop label="Account" button={<><span className="grid size-7 place-items-center rounded-full bg-pine text-[13px] font-semibold text-white">{(me.full_name || me.email)[0].toUpperCase()}</span><ChevronDown size={15} /></>}>{(close) => <div className="p-2"><p className="px-3 py-2"><b className="font-semibold">{me.full_name}</b><span className="block truncate text-soft">{me.email}</span></p><Link href="/account" onClick={close} className="block rounded-lg px-3 py-2 hover:bg-wash">Password and security</Link><button className="flex w-full items-center gap-2 rounded-lg px-3 py-2 hover:bg-wash" onClick={async () => { await session("logout"); location.href = "/login"; }}><LogOut size={16} />Sign out everywhere</button></div>}</Pop>;
}

const COUNTRY: Record<string, [string, string, string]> = { IN: ["India", "Asia/Kolkata", "INR"], US: ["United States", "America/New_York", "USD"], AE: ["United Arab Emirates", "Asia/Dubai", "AED"], GB: ["United Kingdom", "Europe/London", "GBP"], AU: ["Australia", "Australia/Sydney", "AUD"] };
export function NoWorkspace({ me, reload }: { me: Row; reload: () => void }) {
  const { busy, run } = useAction();
  const [country, setCountry] = useState("IN");
  const [, zone, currency] = COUNTRY[country]!;
  return <main className="grid min-h-dvh place-items-center px-4"><form className="w-full max-w-[420px] space-y-4" onSubmit={(e) => { e.preventDefault(); const d = Object.fromEntries(new FormData(e.currentTarget)); void run(async () => { const r = await api("POST", "/workspaces", { ...d, currency }); try { localStorage.setItem("estara_ws", r.id); } catch {} reload(); location.href = "/"; }); }}>
    <h1>Set up your workspace</h1><p className="text-soft">Signed in as {me.email}. Expecting an invitation? Ask your administrator for the link.</p>
    <Label label="Business name"><input className="field" name="name" required maxLength={120} autoFocus /></Label>
    <Label label="Country" help={`Sets the currency (${currency}), how phone numbers are read, and the starting rules for telling callers and asking consent.`}><select className="field" name="country" value={country} onChange={(e) => setCountry(e.target.value)}>{Object.entries(COUNTRY).map(([k, [n]]) => <option key={k} value={k}>{n}</option>)}</select></Label>
    <Label label="Time zone"><select className="field" name="timezone" key={zone} defaultValue={zone}>{Intl.supportedValuesOf("timeZone").concat(zone).filter((z, i, a) => a.indexOf(z) === i && z !== "Asia/Calcutta").map((z) => <option key={z}>{z}</option>)}</select></Label>
    <Button type="submit" kind="main" className="w-full" disabled={busy}>Create workspace</Button><Button kind="quiet" className="w-full" onClick={async () => { await session("logout"); location.href = "/login"; }}>Sign out</Button>
  </form></main>;
}
