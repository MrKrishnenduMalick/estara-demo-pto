"use client";
import { use, useState } from "react";
import { RecordForm, type Field } from "@/components/records";
import { Matches, REQUIREMENT, requirementText } from "@/components/property";
import { Badge, Button, Card, Drawer, Empty, Facts, Go, Load, Page, useAction } from "@/components/ui";
import { api, useApi, type Row } from "@/lib/api";
import { when, words } from "@/lib/format";
import { useSession } from "@/lib/session";

function Evidence({ q }: { q: ReturnType<typeof useApi<Row>> }) {
  const seen = q.data?.units.filter((u: Row) => u.relation !== "rejected" || u.reason) ?? [], ev = q.data?.evidence ?? [];
  if (!seen.length && !ev.length) return null;
  return <Card title="Why these homes"><ul className="divide-y divide-line">{seen.map((u: Row) => <li key={u.id} className="py-3 first:pt-0"><p className="flex flex-wrap items-center gap-2"><b className="font-semibold">{u.title}</b><Badge tone={u.relation === "rejected" ? "bg-rose text-brick" : "bg-mint text-pine-deep"}>{u.relation === "rejected" ? "Turned down" : words(u.relation)}</Badge><span className="text-soft">{when(u.updated_at)}</span>{u.conversation_id && <Go href={`/conversations/${u.conversation_id}`}>See the conversation</Go>}</p>{u.fit.length > 0 && <p className="text-pine">Fits: {u.fit.join(", ")}</p>}{u.miss.length > 0 && <p className="text-ochre">But {u.miss.join("; ")}</p>}{u.relation === "rejected" && <p>They said: {u.reason}</p>}</li>)}</ul>
    {ev.length > 0 && <details className="mt-3"><summary className="link">What the agent looked up ({ev.length})</summary><ul className="mt-2 space-y-2">{ev.map((e: Row, i: number) => <li key={i}><b className="font-semibold">{e.source}</b> <span className="text-soft">turn {e.turn_no}, {when(e.created_at)}</span><span className="line-clamp-4 block text-soft">{e.content}</span></li>)}</ul></details>}</Card>;
}

export default function P({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { ws, can } = useSession();
  const q = useApi<Row>(`/leads/${id}/detail`), re = useApi<Row>(`/realestate/leads/${id}`);
  const [panel, setPanel] = useState<"edit" | "req" | null>(null);
  const { busy, run } = useAction();
  const fields: Field[] = [{ key: "title", label: "About", required: true }, { key: "status", label: "Status", type: "select", options: ["open", "qualified", "converted", "disqualified"], required: true }, { key: "disqualified_reason", label: "Why not", when: (v) => v.status === "disqualified", required: true }, ...(can("crm.all") ? [{ key: "owner_id", label: "Owner", type: "ref", from: "members", show: "full_name" } as Field] : [])];
  return <Load q={q}>{(d) => { const l = d.lead, s = d.scores[0]; return <Page title={l.contact_name || "Unnamed"} lead={<>{l.title} · <Go href={`/contacts/${l.contact_id}`}>Open contact</Go></>} action={can("crm.write") && <><Button disabled={busy} onClick={() => run(async () => { await api("PATCH", `/r/leads/${id}`, { status: "qualified" }); await q.reload(); }, "Marked qualified")}>Mark qualified</Button><Button kind="main" onClick={() => setPanel("edit")}>Edit</Button></>}>
    <div className="grid gap-5 lg:grid-cols-[1.7fr_1fr]"><div className="space-y-5">
      <Card title="What they are looking for" action={can("crm.write") && <button className="link" onClick={() => setPanel("req")}>Change</button>}><Load q={re}>{(r) => <><p>{requirementText(r.requirement, ws.currency) || "Nothing recorded yet. The agent fills this in as they talk, or add it yourself."}</p><Matches leadId={id} data={r} reload={async () => { await re.reload(); await q.reload(); }} /></>}</Load></Card>
      <Evidence q={re} />
      <Card title="Score history">{d.scores.length ? <ul className="divide-y divide-line">{d.scores.map((x: Row) => <li key={x.created_at} className="flex justify-between gap-3 py-2"><span>{when(x.created_at)}</span><span>{x.score} of {x.maximum} <Badge>{x.band}</Badge></span></li>)}</ul> : <Empty title="Not scored yet" />}</Card></div>
      <div className="space-y-5"><Card title={<>Score: {l.score} <Badge>{l.band}</Badge></>}>{s ? <><ul className="space-y-3">{s.factors.map((f: Row) => <li key={f.key}><p className="flex justify-between"><span>{words(f.key)}</span><b className="font-semibold">{f.points} of {f.of}</b></p><div className="mt-1 h-1.5 rounded-sm bg-wash"><i className="block h-full rounded-sm bg-pine" style={{ width: `${f.of ? (100 * f.points) / f.of : 0}%` }} /></div><p className="mt-0.5 text-[13px] text-soft">{f.reason}</p></li>)}</ul><p className="mt-4 text-[13px] text-soft">Rules version {s.model_version}, {when(s.created_at)}</p></> : <p className="text-soft">Not scored yet.</p>}</Card>
        <Card title="Lead"><Facts items={[["Status", <Badge key="s">{l.status}</Badge>], ["Reason", l.disqualified_reason], ["Owner", l.owner_name], ["Source", l.source], ["Arrived", when(l.created_at)]]} /></Card></div></div>
    {panel === "edit" && <Drawer title="Edit lead" onClose={() => setPanel(null)}><RecordForm fields={fields} initial={l} submit="Save" onSave={async (v) => { await api("PATCH", `/r/leads/${id}`, v); setPanel(null); await q.reload(); }} /></Drawer>}
    {panel === "req" && re.data && <Drawer title="What they are looking for" onClose={() => setPanel(null)}><RecordForm fields={REQUIREMENT(ws.currency)} initial={{ listing: "sale", budget_type: "strict", ...re.data.requirement, id: "x" }} submit="Save and match" onSave={async (v) => { const r = { ...re.data!.requirement, ...v }; const keep = Object.fromEntries(["listing", "cities", "localities", "property_types", "bedrooms", "budget", "budget_type", "stretch_pct", "ready_to_move", "possession_by", "purpose", "financing", "must", "near"].filter((k) => r[k] != null).map((k) => [k, r[k]])); await api("PUT", `/realestate/leads/${id}`, keep); setPanel(null); await re.reload(); await q.reload(); }} /></Drawer>}
  </Page>; }}</Load>;
}
