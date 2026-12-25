"use client";
import { useState } from "react";
import { Records } from "@/components/records";
import { Badge, Button, Card, Empty, Label, Load, Page, Table, Tabs, useAction } from "@/components/ui";
import { api, query, useApi, type Row } from "@/lib/api";
import { when, words } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const { can } = useSession();
  const [tab, setTab] = useState("a");
  return <Page title="Audit and security"><Tabs value={tab} onChange={setTab} tabs={[["a", "Audit log"], ...(can("privacy.manage") ? [["s", "Do not contact"], ["d", "Erased people"]] as [string, string][] : []), ...(can("settings.manage") ? [["x", "Support access"]] as [string, string][] : [])]} />
    {tab === "a" && <Log />}
    {tab === "s" && <Records key="s" r={{ name: "suppression", one: "Entry", many: "Entries", write: "privacy.manage", remove: "privacy.manage", empty: "People who reply STOP, unsubscribe or ask an agent to stop are added here by themselves.", fields: [{ key: "value", label: "Phone or email", required: true }, { key: "channel", label: "Not by", type: "select", options: [["all", "Anything"], "email", "whatsapp", "sms"], initial: "all", required: true }, { key: "reason", label: "Reason" }], columns: [{ key: "value", label: "Phone or email" }, { key: "channel", label: "Not by", as: "words" }, { key: "reason", label: "Reason" }, { key: "created_at", label: "Since", as: "day" }] }} />}
    {tab === "d" && <Records key="d" r={{ name: "deletion-requests", one: "Request", many: "Requests", search: false, empty: "Erase a person from their contact page. What was removed is counted here, without saying who.", columns: [{ key: "created_at", label: "Asked", as: "when" }, { key: "requested_by", label: "By" }, { key: "status", label: "Status", as: "badge" }, { key: "report", label: "Removed", render: (r) => r.report ? Object.entries(r.report).map(([k, v]) => `${v} ${k}`).join(", ") : "–" }] }} />}
    {tab === "x" && <Support />}</Page>;
}
function Log() {
  const [action, setAction] = useState("");
  const q = useApi<Row[]>(`/audit${query({ action, limit: 200 })}`);
  return <Card flush title="Who did what" action={<select className="field w-auto" aria-label="Show" value={action} onChange={(e) => setAction(e.target.value)}><option value="">Everything</option>{["contact", "lead", "meeting", "knowledge", "agent", "integration", "llm", "member", "role", "export", "file", "privacy", "visit", "template", "support"].map((a) => <option key={a} value={a}>{words(a)}</option>)}</select>}><Load q={q}>{(d) => d.length ? <Table head={["When", "Who", "What", "Details", "Address"]}>{d.map((x, i) => <tr key={i}><td className="whitespace-nowrap">{when(x.created_at)}</td><td>{x.actor}</td><td>{words(x.action)}</td><td className="text-soft">{Object.entries(x.detail).map(([k, v]) => `${words(k).toLowerCase()}: ${Array.isArray(v) ? v.join(", ") : String(v)}`).join("; ")}</td><td className="text-soft">{x.ip}</td></tr>)}</Table> : <Empty title="Nothing recorded" />}</Load></Card>;
}
function Support() {
  const { busy, run } = useAction();
  return <Card title="Let platform support look" className="max-w-xl"><p className="mb-4 text-soft">Platform staff cannot see this workspace unless you allow it. Access is read only, ends by itself, and every visit is in the audit log.</p><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); const f = e.currentTarget, d = Object.fromEntries(new FormData(f)); void run(async () => { await api("POST", "/support-access", { ...d, hours: Number(d.hours) }); f.reset(); }, "Access given"); }}><Label label="Support person's email" required><input className="field" type="email" name="email" required /></Label><Label label="Reason" required><input className="field" name="reason" minLength={10} required /></Label><Label label="For how long"><select className="field" name="hours"><option value="4">4 hours</option><option value="24">1 day</option><option value="72">3 days</option></select></Label><Button type="submit" kind="main" disabled={busy}>Give access</Button></form><p className="mt-3"><Badge tone="bg-wash text-soft">Read only</Badge></p></Card>;
}
