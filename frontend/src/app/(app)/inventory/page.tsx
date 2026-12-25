"use client";
import Link from "next/link";
import { useState } from "react";
import { Records, save } from "@/components/records";
import { Button, Drawer, Load, Page, useAction } from "@/components/ui";
import { api, useApi, type Row } from "@/lib/api";
import { beds, day, money, words } from "@/lib/format";
import { useSession } from "@/lib/session";

const AV = ["available", "held", "sold", "off_market"], ST: [string, string][] = [["ready", "Ready"], ["under_construction", "Under construction"], ["new_launch", "New launch"]], TY = ["apartment", "villa", "house", "plot", "penthouse", "studio", "office", "shop"];
export default function P() {
  const { can, ws } = useSession();
  const [more, setMore] = useState<Row | null>(null);
  return <Page title="Inventory" lead="Agents quote prices and availability from this list and nowhere else. A change here is live on the next sentence." action={can("inventory.write") && can("crm.all") && <Link className="rounded-lg border border-line bg-card px-3.5 py-2 font-medium hover:bg-wash" href="/imports">Import a sheet</Link>}>
    <Records r={{ name: "units", one: "Home", many: "Homes", write: "inventory.write", remove: "inventory.write", exportable: true, empty: "Add homes one by one, or import a CSV or Excel sheet.", filters: [{ key: "availability", label: "Status", options: AV }, { key: "project_id", label: "Project", type: "ref", from: "projects" }, { key: "listing", label: "For", options: ["sale", "rent"] }, { key: "bedrooms", label: "Bedrooms", options: ["1", "2", "3", "4", "5"] }],
      fields: [{ key: "code", label: "Your code", required: true, half: true, help: "Unique, for example LV-A1" }, { key: "title", label: "Name", required: true, half: true }, { key: "project_id", label: "Project", type: "ref", from: "projects" }, { key: "property_type", label: "Type", type: "select", options: TY, required: true, half: true }, { key: "listing", label: "For", type: "select", options: ["sale", "rent"], initial: "sale", required: true, half: true }, { key: "city", label: "City", required: true, half: true }, { key: "locality", label: "Area", half: true }, { key: "price", label: "Price", type: "money", required: true, half: true }, { key: "currency", label: "Currency", type: "select", options: ["INR", "USD", "AED", "GBP", "AUD"].map((c) => [c, c] as [string, string]), initial: ws.currency, required: true, half: true }, { key: "availability", label: "Status", type: "select", options: AV, initial: "available", required: true, half: true }, { key: "bedrooms", label: "Bedrooms", type: "number", half: true }, { key: "bathrooms", label: "Bathrooms", type: "number", half: true }, { key: "area_sqft", label: "Size (sq ft)", type: "number", half: true }, { key: "floor", label: "Floor", type: "number", half: true }, { key: "facing", label: "Facing", half: true }, { key: "furnishing", label: "Furnishing", half: true }, { key: "parking", label: "Parking spaces", type: "number", half: true }, { key: "has_lift", label: "Lift", type: "bool", half: true }, { key: "construction", label: "Stage", type: "select", options: ST, initial: "ready", required: true, half: true }, { key: "possession_date", label: "Possession", type: "date", half: true }, { key: "amenities", label: "Amenities", type: "list" }, { key: "nearby", label: "Distance to places (km)", type: "map" }, { key: "limitations", label: "Known drawbacks", type: "list", help: "Agents mention these honestly. It builds trust and saves wasted visits." }],
      columns: [{ key: "title", label: "Home", render: (r) => <>{r.title}<span className="block font-normal text-soft">{r.code}{r.project && `, ${r.project}`}</span></> }, { key: "locality", label: "Place", render: (r) => [r.locality, r.city].filter(Boolean).join(", ") }, { key: "bedrooms", label: "Type", render: (r) => `${r.bedrooms ? `${beds(r.bedrooms, r.currency)} ` : ""}${words(r.property_type).toLowerCase()}` }, { key: "price", label: "Price", as: "short", right: true }, { key: "availability", label: "Status", as: "badge" }],
      actions: (r) => <Button small onClick={() => setMore(r)}>Photos and history</Button> }} />
    {more && <More u={more} onClose={() => setMore(null)} />}</Page>;
}
function More({ u, onClose }: { u: Row; onClose: () => void }) {
  const { can } = useSession();
  const media = useApi<{ items: Row[] }>(`/r/media?unit_id=${u.id}`), prices = useApi<{ items: Row[] }>(`/r/unit-prices?unit_id=${u.id}`), states = useApi<{ items: Row[] }>(`/r/unit-status?unit_id=${u.id}`);
  const { busy, run } = useAction();
  return <Drawer title={u.title} onClose={onClose}><h3>Photos and documents</h3><Load q={media}>{(d) => <ul className="mt-2 grid grid-cols-2 gap-3">{d.items.map((m) => <li key={m.id} className="rounded-xl border border-line p-2">{ }
    {m.file_id ? <Photo id={m.file_id} name={m.caption ?? "file"} /> : <img src={m.url} alt={m.caption ?? ""} className="aspect-video w-full rounded-lg object-cover" />}{can("inventory.write") && <button className="mt-1 text-[13px] text-soft hover:text-brick" disabled={busy} onClick={() => run(async () => { await api("DELETE", `/r/media/${m.id}`); await media.reload(); })}>Remove</button>}</li>)}</ul>}</Load>
    {can("inventory.write") && <label className="link mt-3 inline-block cursor-pointer">Upload<input type="file" className="sr-only" accept=".png,.jpg,.jpeg,.pdf" onChange={(e) => { const f = e.target.files?.[0]; if (!f) return; const b = new FormData(); b.append("file", f); void run(async () => { await api("POST", `/realestate/media?unit_id=${u.id}&caption=${encodeURIComponent(f.name)}`, b); await media.reload(); }, "Added"); e.target.value = ""; }} /></label>}
    <h3 className="mt-8">Price history</h3><Load q={prices}>{(d) => <ul className="mt-2 divide-y divide-line">{d.items.map((p) => <li key={p.id} className="flex justify-between py-2"><b className="font-semibold">{money(p.price, p.currency ?? u.currency, true)}</b><span className="text-soft">{day(p.created_at)}, {p.actor}</span></li>)}</ul>}</Load>
    <h3 className="mt-8">Status history</h3><Load q={states}>{(d) => <ul className="mt-2 divide-y divide-line">{d.items.map((p) => <li key={p.id} className="flex justify-between py-2"><b className="font-semibold">{words(p.availability)}</b><span className="text-soft">{day(p.created_at)}, {p.actor}</span></li>)}</ul>}</Load></Drawer>;
}
function Photo({ id, name }: { id: string; name: string }) {
  const { run } = useAction();
  return <button className="link break-all text-left" onClick={() => run(() => save(`/files/${id}`, name))}>{name}</button>;
}
