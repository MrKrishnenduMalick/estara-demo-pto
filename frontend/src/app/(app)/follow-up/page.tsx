"use client";
import Link from "next/link";
import { useState } from "react";
import { Records } from "@/components/records";
import { Badge, Button, Go, Page, Tabs, useAction } from "@/components/ui";
import { api, type Row } from "@/lib/api";
import { when, words } from "@/lib/format";
import { useSession } from "@/lib/session";

const WHY: [string, string][] = [["missed_call", "Missed call"], ["after_call", "After a call"], ["visit_confirmed", "Visit confirmed"], ["visit_reminder", "Visit reminder"], ["no_show", "Missed visit"]];
const LANGS: [string, string][] = [["en", "English"], ["hi", "Hindi"], ["hinglish", "Hinglish"], ["bn", "Bengali"]];
export default function P() {
  const { can } = useSession();
  const [tab, setTab] = useState("f");
  const { busy, run } = useAction();
  return <Page title="Follow-up" lead="Picks up what a call left open: a few messages, only to people who agreed, then a task for your team. It never keeps going." action={can("settings.manage") && <Link className="rounded-lg border border-line bg-card px-3.5 py-2 font-medium hover:bg-wash" href="/settings?tab=f">Timing and limits</Link>}><Tabs value={tab} onChange={setTab} tabs={[["f", "Follow-ups"], ["t", "Message templates"]]} />
    {tab === "f" ? <Records key="f" r={{ name: "follow-ups", one: "Follow-up", many: "Follow-ups", search: false, empty: "Follow-ups start after missed calls, calls with nothing arranged, and confirmed or missed visits.", filters: [{ key: "status", label: "Status", options: ["active", "done", "stopped", "failed"] }, { key: "purpose", label: "Because of", options: WHY }],
      columns: [{ key: "contact_name", label: "Customer", render: (r) => <Go href={`/contacts/${r.contact_id}`}>{r.contact_name || "Unnamed"}</Go> }, { key: "purpose", label: "Because of", as: "words" }, { key: "attempts", label: "Messages", render: (r) => r.attempts.length ? <ul>{r.attempts.map((a: Row) => <li key={a.no}>{a.no}. {words(a.channel)}, {a.outcome} <span className="text-soft">{when(a.at)}{a.detail && `: ${a.detail}`}</span></li>)}</ul> : <span className="text-soft">None yet</span> }, { key: "status", label: "Status", render: (r) => <><Badge>{r.status}</Badge>{r.outcome && <span className="mt-0.5 block max-w-md text-soft">{r.outcome}</span>}</> }, { key: "next_at", label: "Next step", render: (r) => r.status === "active" ? when(r.next_at) : r.task_id ? <Go href="/tasks">Task for your team</Go> : "–" }] }} />
      : <><p className="text-soft">Only approved templates are sent, and a change needs approval again. For WhatsApp, enter the name of the template Meta approved; its numbered blanks are filled in the order they appear in your text.</p>
        <Records key="t" r={{ name: "templates", one: "Template", many: "Templates", search: false, write: "settings.manage", remove: "settings.manage", empty: "Add one template for each kind of follow-up you want.", filters: [{ key: "channel", label: "By", options: ["whatsapp", "email", "sms"] }, { key: "purpose", label: "For", options: WHY }],
          fields: [{ key: "name", label: "Name", required: true }, { key: "channel", label: "By", type: "select", options: [["whatsapp", "WhatsApp"], ["email", "Email"], ["sms", "SMS (US and Australia only)"]], required: true, half: true, initial: "whatsapp" }, { key: "purpose", label: "Sent after", type: "select", options: [["general", "Sent by hand"], ...WHY], required: true, half: true }, { key: "language", label: "Language", type: "select", options: LANGS, initial: "en", required: true, half: true }, { key: "provider_template", label: "Meta template name", when: (v) => v.channel === "whatsapp", required: true, half: true }, { key: "subject", label: "Subject", when: (v) => v.channel === "email", required: true }, { key: "body", label: "Text", type: "area", required: true, help: "May use {{name}}, {{company}}, {{city}}, {{property}} and {{time}}" }],
          columns: [{ key: "name", label: "Name" }, { key: "channel", label: "By", as: "words" }, { key: "purpose", label: "Sent after", as: "words" }, { key: "language", label: "Language", render: (r) => LANGS.find(([k]) => k === r.language)?.[1] ?? r.language }, { key: "approved_by", label: "Approved", render: (r) => r.approved_at ? r.approved_by || "Yes" : <Badge tone="bg-sand text-ochre">Not approved</Badge> }],
          actions: (r: Row, reload) => can("settings.manage") && !r.approved_at && <Button small disabled={busy} onClick={() => run(async () => { await api("POST", `/templates/${r.id}/approve`); reload(); }, "Approved")}>Approve</Button> }} /></>}</Page>;
}
