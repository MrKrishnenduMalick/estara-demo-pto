"use client";
import { useState } from "react";
import { Bars, Lines, Stat, StatRow } from "@/components/charts";
import { Card, cx, Empty, Go, Load, Page } from "@/components/ui";
import { query, useApi, type Row } from "@/lib/api";
import { num, secs, when } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function Overview() {
  const { me, ws, can } = useSession();
  const [n, setN] = useState(30);
  const [start] = useState(() => (d: number) => new Date(Date.now() - (d - 1) * 864e5).toISOString().slice(0, 10));
  const q = useApi(`/reports/overview${query({ start: start(n) })}`, { refreshInterval: 60000 });
  const next = useApi<{ items: Row[] }>("/r/site-visits?status=confirmed&limit=5");
  const tasks = useApi<{ items: Row[] }>("/r/tasks?status=open&limit=6");
  const lines = useApi<Row>(can("calls.read") ? "/voice-lines" : null, { refreshInterval: 10000 });
  const full = lines.data && lines.data.in_use >= lines.data.capacity;
  return <Page title={`Hello, ${me.full_name.split(" ")[0] || "there"}`} lead={can("crm.all") ? `How ${ws.name} is doing.` : "Your own customers and calls."} action={<div className="flex rounded-lg border border-line bg-card p-0.5" role="group" aria-label="Period">{[7, 30, 90].map((d) => <button key={d} aria-pressed={n === d} onClick={() => setN(d)} className={cx("rounded-md px-3 py-1.5", n === d && "bg-mint font-semibold text-pine-deep")}>{d} days</button>)}</div>}>
    {lines.data && (lines.data.in_use > 0 || lines.data.waiting > 0) && <p className={cx("rounded-2xl px-5 py-3", full ? "bg-sand text-ochre" : "bg-mint text-pine-deep")}><b className="font-semibold">{lines.data.in_use} of {lines.data.capacity} voice line{lines.data.capacity > 1 && "s"} in use</b>{lines.data.waiting > 0 && `, ${lines.data.waiting} caller${lines.data.waiting > 1 ? "s" : ""} waiting`}. <Go href="/calls">See calls</Go></p>}
    <Load q={q}>{(d) => <>
      {(d.now.to_confirm > 0 || d.now.overdue > 0 || d.now.handovers > 0) && <div className="flex flex-wrap gap-x-6 gap-y-1 rounded-2xl bg-sand px-5 py-3.5 text-ochre"><b className="font-semibold">Needs a person</b>
        {d.now.to_confirm > 0 && <Go href="/site-visits">{d.now.to_confirm} site visit{d.now.to_confirm > 1 && "s"} to confirm</Go>}{d.now.handovers > 0 && <Go href="/handovers">{d.now.handovers} handover{d.now.handovers > 1 && "s"} waiting</Go>}{d.now.overdue > 0 && <Go href="/tasks">{d.now.overdue} overdue task{d.now.overdue > 1 && "s"}</Go>}</div>}
      <StatRow><Stat label="Calls" value={num(d.now.calls)} note={`${num(d.now.answered)} answered, ${secs(d.now.avg_seconds)} average`} href="/calls" /><Stat label="New leads" value={num(d.now.leads)} note={`${num(d.now.hot)} hot right now`} href="/leads" /><Stat label="Site visits asked for" value={num(d.now.visits_requested)} note={`${num(d.now.to_confirm)} to confirm`} href="/site-visits" /><Stat label="Visits ahead" value={num(d.now.upcoming)} note="Confirmed by your team" href="/site-visits" /></StatRow>
      <div className="grid gap-5 lg:grid-cols-[1.6fr_1fr]">
        <Card title="Calls and site-visit requests by day"><Lines days={d.daily.map((x: Row) => x.day)} series={[{ label: "Calls", color: "#14594b", values: d.daily.map((x: Row) => x.calls) }, { label: "Visit requests", color: "#c47f0a", values: d.daily.map((x: Row) => x.visits) }]} /></Card>
        <Card title="From enquiry to visit">{d.funnel.leads ? <><Bars rows={([["Leads", "leads"], ["Needs known", "requirements_known"], ["Homes matched", "matched"], ["Visit asked for", "visit_requested"], ["Visit confirmed", "visit_confirmed"], ["Visited", "visited"]] as const).map(([l, k]) => ({ label: l, value: d.funnel[k], note: `${Math.round((100 * d.funnel[k]) / d.funnel.leads)}%` }))} /><p className="mt-4 text-[13px] text-soft">Leads that arrived in this period, by the furthest step each has reached.</p></> : <Empty title="No leads in this period" />}</Card>
      </div></>}</Load>
    <div className="grid gap-5 lg:grid-cols-2">
      <Card title="Next site visits" action={<Go href="/site-visits">All site visits</Go>}><Load q={next}>{(d) => d.items.length ? <ul className="divide-y divide-line">{d.items.map((m) => <li key={m.id} className="flex justify-between gap-4 py-2.5"><span className="min-w-0"><Go href={`/contacts/${m.contact_id}`}>{m.contact_name || "Unnamed"}</Go><span className="block truncate text-soft">{m.title}</span></span><span className="whitespace-nowrap">{when(m.starts_at)}</span></li>)}</ul> : <Empty title="Nothing confirmed ahead" />}</Load></Card>
      <Card title="Tasks due" action={<Go href="/tasks">All tasks</Go>}><Load q={tasks}>{(d) => d.items.length ? <ul className="divide-y divide-line">{d.items.map((m) => <li key={m.id} className="flex justify-between gap-4 py-2.5"><span className="min-w-0">{m.title}{m.contact_id && <span className="block"><Go href={`/contacts/${m.contact_id}`}>{m.contact_name || "Unnamed"}</Go></span>}</span><span className={cx("whitespace-nowrap", m.due_at && m.due_at < new Date().toISOString() && "font-medium text-brick")}>{when(m.due_at)}</span></li>)}</ul> : <Empty title="All caught up" />}</Load></Card>
    </div>
  </Page>;
}
