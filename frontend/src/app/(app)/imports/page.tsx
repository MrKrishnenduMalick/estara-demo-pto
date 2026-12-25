"use client";
import { useState } from "react";
import { Records } from "@/components/records";
import { Badge, Button, Card, Label, Page, Table, useAction } from "@/components/ui";
import { api, refreshAll, type Row } from "@/lib/api";
import { words } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const { can } = useSession();
  const [kind, setKind] = useState("contacts");
  const [p, setP] = useState<Row | null>(null);
  const [map, setMap] = useState<Record<string, string | null>>({});
  const [bad, setBad] = useState<string | null>(null);
  const { busy, run } = useAction();
  return <Page title="Import" lead="Bring in a CSV or Excel file. You check the columns first, and see every row that could not be used.">
    <Card title={p ? `Check the columns (${p.total} rows)` : "Choose a file"}>{!p ? <div className="grid max-w-xl gap-4 sm:grid-cols-2"><Label label="What is in it"><select className="field" value={kind} onChange={(e) => setKind(e.target.value)}><option value="contacts">Contacts and leads</option>{can("inventory.write") && <option value="units">Homes (inventory)</option>}</select></Label><Label label="File" help="Up to 20,000 rows"><input className="field" type="file" accept=".csv,.xlsx" disabled={busy} onChange={(e) => { const f = e.target.files?.[0]; if (!f) return; const b = new FormData(); b.append("file", f); void run(async () => { const r = await api("POST", `/imports/${kind}`, b); setP(r); setMap(r.mapping); }); e.target.value = ""; }} /></Label></div>
      : <><Table head={["Your column", "Goes into", "Example"]}>{Object.keys(p.mapping).map((h) => <tr key={h}><td className="font-medium">{h}</td><td><select aria-label={`${h} goes into`} className="field min-w-40" value={map[h] ?? ""} onChange={(e) => setMap({ ...map, [h]: e.target.value || null })}><option value="">Skip</option>{p.fields.map((f: string) => <option key={f} value={f}>{words(f)}{p.required.includes(f) ? " (needed)" : ""}</option>)}</select></td><td className="text-soft">{p.sample.map((r: Row) => r[h]).filter(Boolean).slice(0, 2).join(", ")}</td></tr>)}</Table><div className="mt-4 flex gap-2"><Button kind="main" disabled={busy} onClick={() => run(async () => { await api("POST", `/imports/${p.id}/commit`, { mapping: map }); setP(null); setTimeout(() => void refreshAll("/r/imports"), 2500); }, "Import started")}>Import {p.total} rows</Button><Button onClick={() => setP(null)}>Cancel</Button></div></>}</Card>
    <Records r={{ name: "imports", one: "Import", many: "Imports", search: false, empty: "Past imports are listed here.", columns: [{ key: "file_name", label: "File" }, { key: "kind", label: "Type", as: "words" }, { key: "status", label: "Status", render: (r) => <Badge>{r.status}</Badge> }, { key: "created_n", label: "New", right: true }, { key: "matched_n", label: "Matched", right: true }, { key: "failed_n", label: "Not used", right: true, render: (r) => r.failed_n ? <button className="link" onClick={() => setBad(r.id)}>{r.failed_n}</button> : 0 }, { key: "created_at", label: "When", as: "when" }] }} />
    {bad && <Card title="Rows not used" action={<button className="link" onClick={() => setBad(null)}>Close</button>} flush><Records bare key={bad} r={{ name: "import-rows", one: "Row", many: "Rows", search: false, fixed: { import_id: bad, status: "failed" }, empty: "", columns: [{ key: "row_number", label: "Row" }, { key: "error", label: "Problem" }, { key: "data", label: "Content", render: (r) => <span className="text-soft">{Object.values(r.data).filter(Boolean).join(", ")}</span> }] }} /></Card>}
  </Page>;
}
