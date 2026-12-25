"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { MeetingDetail } from "@/components/meeting";
import { Records } from "@/components/records";
import { Button, cx, Go, Page, Tabs, useAction } from "@/components/ui";
import { api, type Row } from "@/lib/api";
import { when } from "@/lib/format";
import { useSession } from "@/lib/session";

function Visits() {
  const { can } = useSession();
  const [id, setId] = useState<string | null>(useSearchParams().get("id"));
  const [tab, setTab] = useState("v");
  return <Page title="Site visits" lead="The voice agent can ask for a visit but never confirm one. A visit counts as confirmed only when somebody on your team confirms it here."><Tabs value={tab} onChange={setTab} tabs={[["v", "Visits"], ["s", "Visiting times"]]} />
    {tab === "v" ? <Records key="v" r={{ name: "site-visits", one: "Visit", many: "Site visits", exportable: true, empty: "When a caller asks to see a home, the request appears here for your team to confirm.",
      filters: [{ key: "status", label: "Status", options: ["requested", "reschedule_requested", "confirmed", "completed", "no_show", "cancelled"] }, { key: "host_id", label: "Salesperson", type: "ref", from: "members", show: "full_name" }],
      columns: [{ key: "title", label: "Home", render: (r) => <button className="text-left font-medium hover:underline" onClick={() => setId(r.id)}>{r.unit?.title ?? r.title}<span className="block font-normal text-soft">{r.unit?.project}</span></button> }, { key: "contact_name", label: "Customer", render: (r) => <Go href={`/contacts/${r.contact_id}`}>{r.contact_name || "Unnamed"}</Go> }, { key: "starts_at", label: "When", render: (r) => <>{when(r.starts_at)}{r.proposed_starts_at && <span className="block text-ochre">Wants {when(r.proposed_starts_at)}</span>}</> }, { key: "status", label: "Status", as: "badge" }, { key: "host_name", label: "Salesperson" }, { key: "confirmed_by_name", label: "Confirmed by" }],
      actions: (r) => can("meetings.confirm") && ["requested", "reschedule_requested"].includes(r.status) && <Button small kind="main" onClick={() => setId(r.id)}>Review</Button> }} />
      : <Times />}
    {id && <MeetingDetail id={id} onClose={() => setId(null)} />}</Page>;
}
function Times() {
  const { can } = useSession();
  const { busy, run } = useAction();
  const w = can("inventory.write");
  return <><p className="text-soft">Times are made two weeks ahead from the visiting hours in Settings. Close one when nobody is on site. Visits already asked for stay as they are.</p>
    <Records key="s" r={{ name: "visit-slots", one: "Visiting time", many: "Visiting times", search: false, write: "inventory.write", empty: "Times appear when a project has available homes.", filters: [{ key: "place_id", label: "Project", type: "ref", from: "projects" }, { key: "closed", label: "Closed", options: [["false", "Open"], ["true", "Closed"]] }],
      fields: [{ key: "place_id", label: "Project", type: "ref", from: "projects", required: true, onlyNew: true }, { key: "starts_at", label: "Starts", type: "datetime", required: true, onlyNew: true }, { key: "capacity", label: "Customers at a time", type: "number", initial: 1, required: true }],
      columns: [{ key: "starts_at", label: "Starts", as: "when" }, { key: "place", label: "Project" }, { key: "taken", label: "Taken", render: (r) => <span className={cx(r.taken >= r.capacity && "font-medium text-ochre")}>{r.taken} of {r.capacity}</span> }, { key: "closed", label: "Open", render: (r) => r.closed ? "Closed" : "Open" }],
      actions: (r: Row, reload) => w && <Button small disabled={busy} onClick={() => run(async () => { await api("PATCH", `/r/visit-slots/${r.id}`, { closed: !r.closed }); reload(); }, r.closed ? "Open again" : "Closed")}>{r.closed ? "Open" : "Close"}</Button> }} /></>;
}
export default function P() { return <Suspense><Visits /></Suspense>; }
