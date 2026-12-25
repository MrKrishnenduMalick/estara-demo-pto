"use client";
import { useState } from "react";
import { api, refreshAll, useApi, type Row } from "@/lib/api";
import { when, words } from "@/lib/format";
import { useSession } from "@/lib/session";
import { Slots } from "./property";
import { Input } from "./records";
import { Badge, Button, Drawer, Facts, Go, Label, Load, useAction } from "./ui";

function Host({ m, onSaved }: { m: Row; onSaved: () => Promise<unknown> }) {
  const people = useApi<Row[]>("/members");
  const { busy, run } = useAction();
  return <select className="field max-w-60" aria-label="Salesperson" disabled={busy} value={m.host_id ?? ""} onChange={(e) => run(async () => { await api("PATCH", `/r/${m.kind === "site_visit" ? "site-visits" : "meetings"}/${m.id}`, { host_id: e.target.value || null }); await onSaved(); }, "Salesperson saved")}><option value="">Nobody yet</option>{people.data?.filter((p) => p.active).map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}</select>;
}
export function MeetingDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = useSession();
  const q = useApi<Row>(`/r/meetings/${id}`), hist = useApi<Row[]>(`/meetings/${id}/history`), visit = useApi<Row>(q.data?.kind === "site_visit" ? `/realestate/visits/${id}` : null);
  const [mode, setMode] = useState<"move" | "done" | "cancel" | null>(null);
  const [v, set] = useState<Row>({});
  const { busy, run } = useAction();
  const go = (b: Row, m: string) => run(async () => { await api("POST", `/meetings/${id}/status`, b); setMode(null); set({}); await refreshAll("/r/meetings", "/r/site-visits", `/meetings/${id}`, "/reports", "/realestate"); }, m);
  if (mode === "move" && visit.data?.unit_id) return <Slots title="Choose another time" unitId={visit.data.unit_id} onClose={() => setMode(null)} done="New time proposed. Confirm it once the customer agrees." onPick={async (starts_at) => { await api("POST", `/realestate/visits/${id}/reschedule`, { starts_at }); setMode(null); await refreshAll("/r/meetings", "/r/site-visits", `/meetings/${id}`); }} />;
  return <Drawer title={q.data?.kind === "site_visit" ? "Site visit" : "Meeting"} onClose={onClose}><Load q={q}>{(m) => { const past = new Date(m.starts_at) <= new Date(), s = m.status; return <div className="space-y-6">
    <div><h3 className="text-lg">{m.title}</h3><div className="mt-3"><Facts items={[["Customer", <Go key="c" href={`/contacts/${m.contact_id}`}>{m.contact_name || "Unnamed"}</Go>], ["When", when(m.starts_at)], ["New time asked", m.proposed_starts_at && when(m.proposed_starts_at)], ["Where", m.location], ["Property", visit.data?.title && `${visit.data.title} (${visit.data.code})`], ["Status", <Badge key="s">{s}</Badge>], ["Salesperson", can("meetings.confirm") ? <Host key="h" m={m} onSaved={() => refreshAll("/r/meetings", "/r/site-visits")} /> : m.host_name], ["Rating", m.rating && `${m.rating} of 5`], ["Feedback", m.feedback?.notes], ["Notes", m.notes]]} /></div></div>
    {can("meetings.confirm") && !mode && <div className="flex flex-wrap gap-2">
      {["requested", "reschedule_requested"].includes(s) && <Button kind="main" disabled={busy} onClick={() => go({ status: "confirmed" }, "Confirmed")}>Confirm {m.proposed_starts_at ? "new time" : ""}</Button>}
      {s === "confirmed" && past && <><Button kind="main" onClick={() => setMode("done")}>They came</Button><Button disabled={busy} onClick={() => go({ status: "no_show" }, "Marked as not attended")}>They did not come</Button></>}
      {["requested", "confirmed", "reschedule_requested", "no_show"].includes(s) && <Button onClick={() => setMode("move")}>Another time</Button>}{["requested", "confirmed", "reschedule_requested"].includes(s) && <Button kind="danger" onClick={() => setMode("cancel")}>Cancel</Button>}</div>}
    {mode === "move" && <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void go({ status: "reschedule_requested", starts_at: v.at }, "New time proposed"); }}><Label label="New time" required><Input f={{ key: "at", label: "", type: "datetime", required: true }} value={v.at} onChange={(x) => set({ ...v, at: x })} /></Label><Button type="submit" kind="main" disabled={busy}>Propose</Button></form>}
    {mode === "done" && <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void go({ status: "completed", rating: v.rating ? Number(v.rating) : null, feedback: v.notes ? { notes: v.notes } : null }, "Saved"); }}><Label label="How interested were they?"><select className="field" value={v.rating ?? ""} onChange={(e) => set({ ...v, rating: e.target.value })}><option value="">Not sure</option>{["Not at all", "A little", "Somewhat", "Very", "Ready to go ahead"].map((l, i) => <option key={l} value={i + 1}>{l}</option>)}</select></Label><Label label="What they said"><textarea className="field" rows={3} value={v.notes ?? ""} onChange={(e) => set({ ...v, notes: e.target.value })} /></Label><Button type="submit" kind="main" disabled={busy}>Save</Button></form>}
    {mode === "cancel" && <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void go({ status: "cancelled", reason: v.why }, "Cancelled"); }}><Label label="Why?"><input className="field" value={v.why ?? ""} onChange={(e) => set({ ...v, why: e.target.value })} /></Label><div className="flex gap-2"><Button type="submit" kind="danger" disabled={busy}>Cancel it</Button><Button onClick={() => setMode(null)}>Keep it</Button></div></form>}
    <div><h3 className="mb-2">History</h3><ul className="space-y-1.5">{(hist.data ?? []).map((h, i) => <li key={i}>{words(h.to_status)} <span className="text-soft">by {h.actor === "ai" ? "AI agent" : h.actor}, {when(h.created_at)}{h.reason && `: ${h.reason}`}</span></li>)}</ul></div>
  </div>; }}</Load></Drawer>;
}
