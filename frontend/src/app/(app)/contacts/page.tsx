"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { RecordForm, Records } from "@/components/records";
import { Button, Drawer, Page } from "@/components/ui";
import { api } from "@/lib/api";
import { ago } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const { can } = useSession();
  const router = useRouter();
  const [add, setAdd] = useState(false);
  return <Page title="Contacts" lead="Everyone your business talks to." action={<>{can("crm.all") && <><Link className="rounded-lg border border-line bg-card px-3.5 py-2 font-medium hover:bg-wash" href="/contacts/duplicates">Shared numbers</Link>{can("crm.write") && <Link className="rounded-lg border border-line bg-card px-3.5 py-2 font-medium hover:bg-wash" href="/imports">Import</Link>}</>}{can("crm.write") && <Button kind="main" onClick={() => setAdd(true)}>Add contact</Button>}</>}>
    <Records r={{ name: "contacts", one: "Contact", many: "Contacts", exportable: true, href: (r) => `/contacts/${r.id}`, empty: "Everybody who calls is saved here. You can also import a list or add one yourself.", filters: [{ key: "owner_id", label: "Owner", type: "ref", from: "members", show: "full_name" }, { key: "language", label: "Language", options: [["en", "English"], ["hi", "Hindi"], ["hinglish", "Hinglish"], ["bn", "Bengali"]] }],
      columns: [{ key: "full_name", label: "Name", render: (r) => r.full_name || "Unnamed" }, { key: "points", label: "Phone and email", render: (r) => r.points.map((p: { value: string }) => p.value).join(", ") || "–" }, { key: "city", label: "City" }, { key: "owner_name", label: "Owner" }, { key: "last_activity_at", label: "Last activity", render: (r) => ago(r.last_activity_at) }] }} />
    {add && <Drawer title="Add contact" onClose={() => setAdd(false)}><RecordForm submit="Add contact" initial={{}} fields={[{ key: "full_name", label: "Name" }, { key: "phone", label: "Phone" }, { key: "email", label: "Email" }, { key: "company", label: "Company" }, { key: "city", label: "City", half: true }, { key: "language", label: "Language", type: "select", options: [["en", "English"], ["hi", "Hindi"], ["hinglish", "Hinglish"], ["bn", "Bengali"]], half: true }, { key: "source", label: "Create a lead from", type: "select", options: [["manual", "Added by staff"], ["inbound_call", "They called us"]], help: "Leave empty to save only the contact" }]}
      onSave={async (v) => { const r = await api("POST", "/contacts", v); router.push(`/contacts/${r.id}`); }} /></Drawer>}
  </Page>;
}
