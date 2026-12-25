"use client";
import { useState } from "react";
import { Records } from "@/components/records";
import { Page, Tabs } from "@/components/ui";
const STAGE: [string, string][] = [["ready", "Ready"], ["under_construction", "Under construction"], ["new_launch", "New launch"]];
export default function P() {
  const [tab, setTab] = useState("p");
  return <Page title="Projects"><Tabs value={tab} onChange={setTab} tabs={[["p", "Projects"], ["d", "Developers"]]} />
    {tab === "p" ? <Records key="p" r={{ name: "projects", one: "Project", many: "Projects", write: "inventory.write", remove: "inventory.write", empty: "Add a project, then its homes. A home can also stand alone.", filters: [{ key: "construction", label: "Stage", options: STAGE }, { key: "developer_id", label: "Developer", type: "ref", from: "developers" }],
      fields: [{ key: "name", label: "Name", required: true }, { key: "developer_id", label: "Developer", type: "ref", from: "developers" }, { key: "city", label: "City", required: true, half: true }, { key: "locality", label: "Area", half: true }, { key: "address", label: "Address", type: "area" }, { key: "construction", label: "Stage", type: "select", options: STAGE, initial: "under_construction", required: true, half: true }, { key: "possession_date", label: "Possession", type: "date", half: true }, { key: "rera_number", label: "RERA number" }, { key: "amenities", label: "Shared amenities", type: "list" }, { key: "latitude", label: "Latitude", type: "number", half: true }, { key: "longitude", label: "Longitude", type: "number", half: true }, { key: "description", label: "Description", type: "area", help: "Agents may repeat this to customers, so keep it factual." }],
      columns: [{ key: "name", label: "Name" }, { key: "developer", label: "Developer" }, { key: "locality", label: "Place", render: (r) => [r.locality, r.city].filter(Boolean).join(", ") }, { key: "construction", label: "Stage", as: "words" }, { key: "possession_date", label: "Possession", as: "day" }, { key: "units", label: "Available", right: true, render: (r) => `${r.available_units} of ${r.units}` }] }} />
      : <Records key="d" r={{ name: "developers", one: "Developer", many: "Developers", write: "inventory.write", remove: "inventory.write", empty: "", fields: [{ key: "name", label: "Name", required: true }, { key: "description", label: "About", type: "area" }], columns: [{ key: "name", label: "Name" }, { key: "description", label: "About" }] }} />}</Page>;
}
