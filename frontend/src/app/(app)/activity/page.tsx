"use client";
import { Records } from "@/components/records";
import { Go, Page } from "@/components/ui";
export default function P() {
  return <Page title="Activity" lead="Everything that happened with your customers, newest first."><Records r={{ name: "activities", one: "Activity", many: "Activity", search: false, empty: "Calls, messages, meetings and changes will show here.", filters: [{ key: "kind", label: "Type", options: ["lead.created", "lead.repeat", "call.started", "call.ended", "call.missed", "form.submitted", "meeting.requested", "meeting.confirmed", "meeting.completed", "stage.changed", "message.sent", "task.created"] }],
    columns: [{ key: "occurred_at", label: "When", as: "when" }, { key: "contact_name", label: "Contact", render: (r) => r.contact_id ? <Go href={`/contacts/${r.contact_id}`}>{r.contact_name || "Unnamed"}</Go> : "–" }, { key: "summary", label: "What happened", render: (r) => <span className="block max-w-xl">{r.summary}</span> }, { key: "actor", label: "By", render: (r) => r.actor === "ai" ? "AI agent" : r.actor }] }} /></Page>;
}
