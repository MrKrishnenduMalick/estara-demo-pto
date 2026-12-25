"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { MeetingDetail } from "@/components/meeting";
import { Records } from "@/components/records";
import { Go, Page } from "@/components/ui";
import { when } from "@/lib/format";

function Meetings() {
  const [id, setId] = useState<string | null>(useSearchParams().get("id"));
  return <Page title="Meetings" lead="Calls and office meetings. Site visits have their own page. Agents can only ask for a time; one of your team confirms it.">
    <Records r={{ name: "meetings", one: "Meeting", many: "Meetings", exportable: true, fixed: { kind: "meeting" }, empty: "Meetings that customers ask for appear here to confirm.", filters: [{ key: "status", label: "Status", options: ["requested", "reschedule_requested", "confirmed", "completed", "no_show", "cancelled"] }, { key: "host_id", label: "Host", type: "ref", from: "members", show: "full_name" }],
      columns: [{ key: "title", label: "About", render: (r) => <button className="text-left font-medium hover:underline" onClick={() => setId(r.id)}>{r.title}</button> }, { key: "contact_name", label: "Customer", render: (r) => <Go href={`/contacts/${r.contact_id}`}>{r.contact_name || "Unnamed"}</Go> }, { key: "starts_at", label: "When", render: (r) => <>{when(r.starts_at)}{r.proposed_starts_at && <span className="block text-ochre">Wants {when(r.proposed_starts_at)}</span>}</> }, { key: "status", label: "Status", as: "badge" }, { key: "requested_by", label: "Asked by", render: (r) => r.requested_by === "ai" ? "AI agent" : r.requested_by }, { key: "host_name", label: "Host" }] }} />
    {id && <MeetingDetail id={id} onClose={() => setId(null)} />}
  </Page>;
}
export default function P() { return <Suspense><Meetings /></Suspense>; }
