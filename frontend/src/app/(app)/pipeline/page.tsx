"use client";
import Link from "next/link";
import { useState } from "react";
import { RecordForm, Records } from "@/components/records";
import { Button, Card, cx, Drawer, Label, Load, Page, Tabs, useAction } from "@/components/ui";
import { api, useApi, type Row } from "@/lib/api";
import { ago, money } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const { ws, can } = useSession();
  const pipes = useApi<{ items: Row[] }>("/r/pipelines");
  const [picked, setPicked] = useState<string | null>(null);
  const pid = picked ?? pipes.data?.items.find((p) => p.is_default)?.id ?? pipes.data?.items[0]?.id;
  const stages = useApi<{ items: Row[] }>(pid ? `/r/stages?pipeline_id=${pid}` : null), deals = useApi<{ items: Row[]; total: number }>(pid ? `/r/deals?pipeline_id=${pid}&limit=500` : null);
  const [tab, setTab] = useState("board");
  const [lost, setLost] = useState<{ deal: Row; stage: Row } | null>(null);
  const [open, setOpen] = useState<Row | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const { busy, run } = useAction();
  const move = (deal: Row, stage: Row, lost_reason?: string) => { if (stage.id === deal.stage_id) return; if (stage.kind === "lost" && !lost_reason) { setLost({ deal, stage }); return; } void run(async () => { await api("POST", `/deals/${deal.id}/move`, { stage_id: stage.id, lost_reason }); setLost(null); await deals.reload(); }); };
  return <Page title="Pipeline" lead="Drag a deal, or use its menu, to move it. Every move is kept in its history." action={(pipes.data?.items.length ?? 0) > 1 && <select className="field w-auto" aria-label="Pipeline" value={pid} onChange={(e) => setPicked(e.target.value)}>{pipes.data!.items.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}>
    <Tabs value={tab} onChange={setTab} tabs={[["board", "Board"], ["stages", "Stages"], ["pipes", "Pipelines"]]} />
    {tab === "board" && <Load q={stages}>{(s) => <Load q={deals}>{(d) => <div className="-mx-4 flex gap-3 overflow-x-auto px-4 pb-4 sm:-mx-8 sm:px-8">{s.items.map((st) => { const rows = d.items.filter((x) => x.stage_id === st.id); return <section key={st.id} aria-label={st.name} onDragOver={(e) => { e.preventDefault(); setOver(st.id); }} onDragLeave={() => setOver(null)} onDrop={(e) => { e.preventDefault(); setOver(null); const x = d.items.find((v) => v.id === e.dataTransfer.getData("text")); if (x) move(x, st); }} className={cx("w-[270px] shrink-0 rounded-2xl p-2.5", over === st.id ? "bg-mint" : "bg-wash")}>
      <header className="px-1.5 pb-2.5"><h2 className="text-[15px]">{st.name} <span className="font-normal text-soft">{rows.length}</span></h2><p className="text-[13px] text-soft">{money(rows.reduce((a, x) => a + Number(x.value ?? 0), 0), ws.currency, true)}</p></header>
      <ul className="min-h-16 space-y-2">{rows.map((x) => <li key={x.id} draggable={can("crm.write")} onDragStart={(e) => e.dataTransfer.setData("text", x.id)} className="rounded-xl border border-line bg-card p-3"><button className="block w-full text-left font-medium hover:underline" onClick={() => setOpen(x)}>{x.title}</button><p className="mt-0.5"><Link className="text-soft hover:underline" href={`/contacts/${x.contact_id}`}>{x.contact_name || "Unnamed"}</Link></p><p className="mt-1.5 flex items-center justify-between"><b className="font-semibold">{money(x.value, x.currency, true)}</b><span className="text-[13px] text-soft">{ago(x.updated_at)}</span></p>{x.lost_reason && <p className="mt-1 text-[13px] text-soft">{x.lost_reason}</p>}
        {can("crm.write") && <select aria-label={`Move ${x.title}`} className="mt-2 w-full rounded-md border border-line bg-card px-2 py-1 text-[13px]" disabled={busy} value={x.stage_id} onChange={(e) => move(x, s.items.find((v) => v.id === e.target.value)!)}>{s.items.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select>}</li>)}</ul></section>; })}</div>}</Load>}</Load>}
    {tab === "board" && deals.data?.total === 0 && <Card><p className="text-soft">Add a deal from a contact&apos;s page when a lead becomes serious.</p></Card>}
    {tab === "stages" && pid && <Records key={pid} r={{ name: "stages", one: "Stage", many: "Stages", search: false, fixed: { pipeline_id: pid }, write: "settings.manage", remove: "settings.manage", empty: "", fields: [{ key: "name", label: "Name", required: true }, { key: "position", label: "Order", type: "number", required: true, half: true }, { key: "kind", label: "Means", type: "select", options: [["open", "Still open"], ["won", "Won"], ["lost", "Lost"]], initial: "open", required: true, half: true }], columns: [{ key: "position", label: "Order" }, { key: "name", label: "Name" }, { key: "kind", label: "Means", as: "badge" }] }} />}
    {tab === "pipes" && <Records r={{ name: "pipelines", one: "Pipeline", many: "Pipelines", search: false, write: "settings.manage", empty: "", fields: [{ key: "name", label: "Name", required: true }], columns: [{ key: "name", label: "Name" }, { key: "is_default", label: "Used for new deals" }] }} />}
    {lost && <Drawer title={`${lost.deal.title} was lost`} onClose={() => setLost(null)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); move(lost.deal, lost.stage, String(new FormData(e.currentTarget).get("why"))); }}><Label label="Why?" required><textarea name="why" className="field" rows={3} required autoFocus /></Label><Button type="submit" kind="main" disabled={busy}>Move to {lost.stage.name}</Button></form></Drawer>}
    {open && <Drawer title="Edit deal" onClose={() => setOpen(null)}><RecordForm submit="Save" initial={open} fields={[{ key: "title", label: "Name", required: true }, { key: "value", label: "Value", type: "money", half: true }, { key: "expected_close", label: "Expected by", type: "date", half: true }, ...(can("crm.all") ? [{ key: "owner_id", label: "Owner", type: "ref" as const, from: "members", show: "full_name" }] : [])]} onSave={async (v) => { await api("PATCH", `/r/deals/${open.id}`, v); setOpen(null); await deals.reload(); }} /></Drawer>}
  </Page>;
}
