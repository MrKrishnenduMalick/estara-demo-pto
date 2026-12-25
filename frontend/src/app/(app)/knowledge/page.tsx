"use client";
import { useState } from "react";
import { RecordForm, Records } from "@/components/records";
import { Badge, Button, Drawer, Label, Load, Page, useAction } from "@/components/ui";
import { api, refreshAll, useApi, type Row } from "@/lib/api";
import { day, num, when } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const { can } = useSession();
  const [open, setOpen] = useState<string | null>(null);
  const [add, setAdd] = useState(false);
  return <Page title="Knowledge" lead="Agents answer factual questions from these documents, and only from versions one of your team has approved." action={can("knowledge.write") && <Button kind="main" onClick={() => setAdd(true)}>Add knowledge</Button>}>
    <Records r={{ name: "documents", one: "Document", many: "Documents", empty: "Add your policies, brochures, fee lists and frequently asked questions.", filters: [{ key: "status", label: "Status", options: ["pending", "verified", "needs_review", "rejected", "outdated", "archived"] }, { key: "visibility", label: "Used by", options: [["agent", "Agents"], ["staff", "Staff only"]] }],
      columns: [{ key: "title", label: "Document", render: (r) => <button className="text-left font-medium hover:underline" onClick={() => setOpen(r.id)}>{r.title}</button> }, { key: "category", label: "Kind" }, { key: "project", label: "Project" }, { key: "status", label: "Status", render: (r) => <span className="flex flex-wrap gap-1.5"><Badge>{r.status}</Badge>{r.status === "verified" && r.versions[0].status === "pending" && <Badge>{"new version to review"}</Badge>}{r.versions[0].status === "processing" && <Badge>processing</Badge>}{r.versions[0].status === "failed" && <Badge>failed</Badge>}</span> }, { key: "visibility", label: "Used by", render: (r) => r.visibility === "staff" ? "Staff only" : "Agents" }, { key: "review_by", label: "Review by", as: "day" }, { key: "updated_at", label: "Changed", as: "when" }] }} />
    {add && <Add onClose={() => setAdd(false)} onDone={(id) => { setAdd(false); setOpen(id); void refreshAll("/r/documents"); }} />}
    {open && <Doc id={open} onClose={() => { setOpen(null); void refreshAll("/r/documents"); }} />}</Page>;
}
function Add({ onClose, onDone, doc }: { onClose: () => void; onDone: (id: string) => void; doc?: Row }) {
  const [kind, setKind] = useState("file");
  const { busy, run } = useAction();
  return <Drawer title={doc ? "Add a new version" : "Add knowledge"} onClose={onClose}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); void run(async () => { let r: Row; if (kind === "file") { if (doc) f.append("document_id", doc.id); r = await api("POST", "/knowledge/documents", f); } else { const d = Object.fromEntries(f); r = await api("POST", kind === "url" ? "/knowledge/urls" : "/knowledge/texts", { ...d, title: d.title || doc?.title, ...(doc ? { document_id: doc.id } : {}) }); } onDone(r.document.id); }, "Added. It is being read now."); }}>
    <Label label="From"><select className="field" value={kind} onChange={(e) => setKind(e.target.value)}><option value="file">A file</option><option value="text">Text I will type</option>{!doc && <option value="url">A web page or data address</option>}</select></Label>
    {!doc && <Label label="Title" required={kind === "text"}><input className="field" name="title" required={kind === "text"} /></Label>}
    {kind === "file" && <Label label="File" required help="PDF, Word, text, Markdown, CSV or JSON. Scanned pages are read too."><input className="field" type="file" name="file" accept=".pdf,.docx,.txt,.md,.csv,.json" required /></Label>}
    {kind === "url" && <Label label="Address" required help="Checked daily. A changed page waits for your approval."><input className="field" name="url" type="url" placeholder="https://" required /></Label>}
    {kind === "text" && <Label label="Text" required help="Start headings with # to keep topics apart."><textarea className="field" name="text" rows={12} minLength={10} required /></Label>}
    <Button type="submit" kind="main" disabled={busy}>{busy ? "Adding…" : "Add"}</Button></form></Drawer>;
}
function Doc({ id, onClose }: { id: string; onClose: () => void }) {
  const { can } = useSession();
  const q = useApi<Row>(`/r/documents/${id}`, { refreshInterval: (d: Row | undefined) => (d?.versions[0]?.status === "processing" ? 1500 : 0) });
  const [see, setSee] = useState<string | null>(null);
  const [mode, setMode] = useState<"edit" | "version" | null>(null);
  const [by, setBy] = useState("");
  const { busy, run } = useAction();
  const parts = useApi<Row[]>(see ? `/knowledge/versions/${see}/chunks` : null);
  const decide = (version_id: string, decision: string) => run(async () => { await api("POST", `/knowledge/documents/${id}/decision`, { version_id, decision, review_by: by || null }); await q.reload(); }, decision === "verified" ? "Approved. Agents use it from now on." : "Rejected");
  if (mode === "version" && q.data) return <Add doc={q.data} onClose={() => setMode(null)} onDone={() => { setMode(null); void q.reload(); }} />;
  return <Drawer wide title="Document" onClose={onClose}><Load q={q}>{(d) => mode === "edit" ? <RecordForm submit="Save" initial={d} fields={[{ key: "title", label: "Title", required: true }, { key: "category", label: "Kind" }, { key: "review_by", label: "Review by", type: "date", help: "After this date agents stop using it until somebody checks it." }, { key: "visibility", label: "Used by", type: "select", options: [["agent", "Agents and staff"], ["staff", "Staff only"]], required: true }, { key: "project_id", label: "About this project", type: "ref", from: "projects" }, { key: "agent_ids", label: "Only these agents", type: "refs", from: "agents", help: "Choose none to let every agent use it" }]} onSave={async (v) => { await api("PATCH", `/r/documents/${id}`, v); setMode(null); await q.reload(); }} onDelete={can("knowledge.verify") ? async () => { await api("DELETE", `/r/documents/${id}`); onClose(); } : undefined} /> : <div className="space-y-5">
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="text-lg">{d.title}</h3><p className="mt-1 flex items-center gap-2 text-soft"><Badge>{d.status}</Badge>{d.category}{d.review_by && `, review by ${day(d.review_by)}`}</p></div>{can("knowledge.write") && <span className="flex flex-wrap gap-2"><Button small onClick={() => setMode("version")}>New version</Button><Button small onClick={() => setMode("edit")}>Edit</Button>{can("knowledge.verify") && (["archived", "outdated", "needs_review"].includes(d.status) ? <Button small disabled={busy} onClick={() => run(async () => { await api("PATCH", `/r/documents/${id}`, { status: "verified", ...(d.status === "needs_review" ? { review_by: null } : {}) }); await q.reload(); })}>Use again</Button> : d.status === "verified" && <Button small disabled={busy} onClick={() => run(async () => { await api("PATCH", `/r/documents/${id}`, { status: "outdated" }); await q.reload(); }, "Agents have stopped using it")}>Mark outdated</Button>)}</span>}</div>
    <ul className="space-y-3">{d.versions.map((v: Row) => <li key={v.id} className="rounded-xl border border-line p-4"><p className="flex flex-wrap items-center gap-2"><b className="font-semibold">Version {v.version}</b><Badge>{v.status === "verified" ? "live" : v.status}</Badge><span className="text-soft">{when(v.created_at)}</span></p>{v.error && <p className="mt-1 text-brick">{v.error}</p>}
      {v.chunks > 0 && <p className="mt-1 text-soft">{v.chunks} passages. {v.embedded === v.chunks ? "Searchable by meaning and by words." : v.embedded ? `${v.embedded} searchable by meaning.` : "Searchable by words only: add an embedding model in AI models to search by meaning."}{v.pages.some((p: Row) => p.ocr) && " Some pages were scans; check them for misread numbers."}</p>}
      {can("knowledge.verify") && ["pending", "rejected", "superseded"].includes(v.status) && <div className="mt-3 flex flex-wrap items-end gap-2"><Label label="Review again by (optional)"><input type="date" className="field" value={by} onChange={(e) => setBy(e.target.value)} /></Label><Button kind="main" disabled={busy} onClick={() => decide(v.id, "verified")}>{v.status === "superseded" ? "Go back to this" : "Approve"}</Button>{v.status === "pending" && <Button disabled={busy} onClick={() => decide(v.id, "rejected")}>Reject</Button>}</div>}
      {v.chunks > 0 && <button className="link mt-3" onClick={() => setSee(see === v.id ? null : v.id)}>{see === v.id ? "Hide the text" : "Read what was extracted"}</button>}
      {see === v.id && <Load q={parts}>{(p) => <ol className="mt-3 space-y-3 border-t border-line pt-3">{p.map((x) => <li key={x.ordinal}><p className="text-[13px] text-soft">{x.section}{x.page && `, page ${num(x.page)}`}{x.is_table && ", table"}</p><p className="whitespace-pre-wrap">{x.text}</p></li>)}</ol>}</Load>}</li>)}</ul></div>}</Load></Drawer>;
}
