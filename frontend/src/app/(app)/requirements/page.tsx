"use client";
import { requirementText } from "@/components/property";
import { Records } from "@/components/records";
import { Badge, Page } from "@/components/ui";
import { ago } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const { ws } = useSession();
  return <Page title="Requirements" lead="What each person is looking for, as they said it on a call or as your team recorded it. Open one to see the homes that fit, and why."><Records r={{ name: "requirements", one: "Requirement", many: "Requirements", search: false, exportable: true, href: (r) => `/leads/${r.lead_id}`, empty: "Requirements fill in as callers talk to the voice agent.",
    filters: [{ key: "bedrooms", label: "Bedrooms", options: ["1", "2", "3", "4", "5"] }, { key: "listing", label: "To", options: [["sale", "Buy"], ["rent", "Rent"]] }],
    columns: [{ key: "contact_name", label: "Person", render: (r) => r.contact_name || "Unnamed" }, { key: "budget", label: "Looking for", render: (r) => <span className="line-clamp-2 min-w-60 max-w-lg">{requirementText(r, ws.currency)}</span> }, { key: "band", label: "Score", render: (r) => <Badge>{r.band}</Badge> }, { key: "matched", label: "Homes matched", right: true }, { key: "rejected", label: "Turned down", right: true }, { key: "updated_at", label: "Changed", render: (r) => ago(r.updated_at) }] }} /></Page>;
}
