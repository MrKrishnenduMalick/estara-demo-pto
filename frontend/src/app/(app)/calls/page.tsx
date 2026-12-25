"use client";
import { Records } from "@/components/records";
import { Badge, Card, Go, Page } from "@/components/ui";
import { useApi, type Row } from "@/lib/api";
import { ago, secs } from "@/lib/format";

export default function Calls() {
  const live = useApi<{ items: Row[] }>("/r/calls?status=in_progress&limit=50", { refreshInterval: 5000 });
  return <Page title="Calls" lead="Every incoming call, including the ones where nobody spoke.">
    {live.data && live.data.items.length > 0 && <Card title={`Happening now (${live.data.items.length})`}><ul className="divide-y divide-line">{live.data.items.map((c) => <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5"><span><b className="font-semibold">{c.contact_name || c.from_number || "Browser test"}</b> <span className="text-soft">with {c.agent}, started {ago(c.answered_at ?? c.started_at)}</span></span><Go href={`/calls/${c.id}`}>Follow live</Go></li>)}</ul></Card>}
    <Records r={{ name: "calls", one: "Call", many: "Calls", search: false, exportable: true, href: (r) => `/calls/${r.id}`, empty: "Calls appear here the moment they arrive. Connect a phone number to begin.",
      filters: [{ key: "status", label: "Status", options: ["ended", "no_answer", "failed", "busy", "in_progress"] }, { key: "agent_id", label: "Agent", type: "ref", from: "agents" }],
      columns: [{ key: "contact_name", label: "Customer", render: (r) => r.contact_name || r.from_number || "Browser test" }, { key: "started_at", label: "When", as: "when" }, { key: "duration_seconds", label: "Length", render: (r) => secs(r.duration_seconds) }, { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> }, { key: "agent", label: "Agent" }, { key: "summary", label: "Summary", render: (r) => <span className="line-clamp-2 min-w-56 max-w-md">{r.summary ?? r.end_reason ?? "–"}</span> }] }} />
  </Page>;
}
