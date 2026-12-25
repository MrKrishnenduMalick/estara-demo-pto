"use client";
import { Records } from "@/components/records";
import { Badge, Page } from "@/components/ui";
import { ago } from "@/lib/format";

export default function P() {
  return <Page title="Leads" lead="One open enquiry per person. The score is worked out from fixed rules you can read and change."><Records r={{ name: "leads", one: "Lead", many: "Leads", write: "crm.write", exportable: true, href: (r) => `/leads/${r.id}`, empty: "Every incoming call becomes a lead. You can also add one yourself.",
    filters: [{ key: "status", label: "Status", options: ["open", "qualified", "converted", "disqualified"] }, { key: "band", label: "Score", options: ["hot", "warm", "cold"] }, { key: "owner_id", label: "Owner", type: "ref", from: "members", show: "full_name" }, { key: "source_id", label: "Source", type: "ref", from: "sources", show: "label" }],
    fields: [{ key: "contact_id", label: "Contact", type: "ref", from: "contacts", show: "full_name", required: true }, { key: "title", label: "About", required: true }],
    columns: [{ key: "contact_name", label: "Person", render: (r) => r.contact_name || "Unnamed" }, { key: "title", label: "About" }, { key: "score", label: "Score", render: (r) => <span className="flex items-center gap-2">{r.score}<Badge>{r.band}</Badge></span> }, { key: "status", label: "Status", as: "badge" }, { key: "source", label: "Source" }, { key: "owner_name", label: "Owner" }, { key: "updated_at", label: "Changed", render: (r) => ago(r.updated_at) }] }} /></Page>;
}
