"use client";
import { Records } from "@/components/records";
import { Go, Page } from "@/components/ui";

export default function P() {
  return <Page title="Handovers" lead="Customers the agent passed to a person, with what was said and what is still open."><Records r={{ name: "handovers", one: "Handover", many: "Handovers", search: false, add: false, write: "crm.write", empty: "When a customer asks for a person, or the agent cannot settle something, it appears here.",
    filters: [{ key: "status", label: "Status", options: ["requested", "callback", "failed", "connected", "closed"] }, { key: "assignee_id", label: "Assigned to", type: "ref", from: "members", show: "full_name" }],
    fields: [{ key: "status", label: "Status", type: "select", options: ["requested", "callback", "connected", "closed"], required: true }, { key: "assignee_id", label: "Assigned to", type: "ref", from: "members", show: "full_name" }],
    columns: [{ key: "contact_name", label: "Customer", render: (r) => r.contact_name || "Unnamed" }, { key: "reason", label: "Reason" }, { key: "summary", label: "Summary", render: (r) => <span className="block min-w-64 max-w-md">{r.summary}{r.open_questions.length > 0 && <span className="mt-1 block text-soft">Open: {r.open_questions.join("; ")}</span>}</span> }, { key: "status", label: "Status", as: "badge" }, { key: "created_at", label: "Asked", as: "when" }, { key: "x", label: "", render: (r) => r.conversation_id && <Go href={`/conversations/${r.conversation_id}`}>Conversation</Go> }] }} /></Page>;
}
