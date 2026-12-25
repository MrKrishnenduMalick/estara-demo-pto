"use client";
import { useState } from "react";
import { Records } from "@/components/records";
import { Badge, Button, Card, Empty, Load, Page, Tabs, useAction } from "@/components/ui";
import { api, useApi, type Row } from "@/lib/api";
import { when, words } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const [tab, setTab] = useState("ask");
  return <Page title="Test answers" lead="See what an agent would find before a customer asks."><Tabs value={tab} onChange={setTab} tabs={[["ask", "Ask a question"], ["sets", "Test sets"]]} />{tab === "ask" ? <Ask /> : <Sets />}</Page>;
}
function Ask() {
  const [q, setQ] = useState("");
  const [r, setR] = useState<Row | null>(null);
  const { busy, run } = useAction();
  return <Card><form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => setR(await api("POST", "/knowledge/search", { query: q }))); }}><input className="field" aria-label="Question" placeholder="For example: is the booking amount refundable?" minLength={2} required value={q} onChange={(e) => setQ(e.target.value)} /><Button type="submit" kind="main" disabled={busy}>Search</Button></form>
    {r && <div className="mt-5 space-y-4">{r.conflict && <p className="rounded-lg bg-sand px-3 py-2 text-ochre">Two approved documents give different numbers. An agent would not choose between them. Correct one.</p>}<p className="text-soft">{r.semantic ? "Searched by words and by meaning." : `Searched by words only. ${r.note ?? ""}.`}</p>{r.results.length ? r.results.map((x: Row) => <article key={x.id} className="border-t border-line pt-3"><p><b className="font-semibold">{x.title}</b> <span className="text-soft">{x.section}{x.page && `, page ${x.page}`}, match {Math.round(x.score * 100)}</span></p><p className="mt-1 whitespace-pre-wrap">{x.text}</p></article>) : <Empty title="Nothing approved covers this">An agent would say it does not have this confirmed and offer to have a colleague check.</Empty>}</div>}</Card>;
}
function Sets() {
  const { can } = useSession();
  const sets = useApi<{ items: Row[] }>("/r/eval-sets");
  const [id, setId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const cur = id ?? sets.data?.items[0]?.id;
  const runs = useApi<{ items: Row[] }>(cur ? `/r/eval-runs?set_id=${cur}` : null);
  const last = runs.data?.items[0];
  const { busy, run } = useAction();
  return <Load q={sets}>{(s) => <><Card><div className="flex flex-wrap items-end gap-3">{s.items.length > 0 && <select className="field w-auto" aria-label="Test set" value={cur} onChange={(e) => setId(e.target.value)}>{s.items.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>}{cur && can("knowledge.write") && <Button kind="main" disabled={busy} onClick={() => run(async () => { await api("POST", `/knowledge/eval-sets/${cur}/run`, {}); await runs.reload(); })}>{busy ? "Running…" : "Run test"}</Button>}{can("knowledge.write") && <form className="ml-auto flex gap-2" onSubmit={(e) => { e.preventDefault(); void run(async () => { const x = await api("POST", "/r/eval-sets", { name }); setName(""); await sets.reload(); setId(x.id); }); }}><input className="field" aria-label="New set name" placeholder="New set name" required value={name} onChange={(e) => setName(e.target.value)} /><Button type="submit">Add set</Button></form>}</div>
      {last && <div className="mt-5"><p className="flex flex-wrap items-center gap-2"><Badge tone={last.passed ? "bg-mint text-pine-deep" : "bg-rose text-brick"}>{last.passed ? "Passed" : "Did not pass"}</Badge><span className="text-soft">{when(last.created_at)}, {last.metrics.cases} questions, needs 90%</span></p><dl className="mt-3 flex flex-wrap gap-x-8 gap-y-2">{([["recall", "Right document found"], ["first", "Right document first"], ["precision", "Results that were relevant"], ["refusal", "Stayed silent when it should"], ["conflict", "Conflicts noticed"]] as const).filter(([k]) => last.metrics[k] != null).map(([k, l]) => <div key={k}><dt className="text-soft">{l}</dt><dd className="text-xl font-semibold">{Math.round(last.metrics[k] * 100)}%</dd></div>)}</dl></div>}</Card>
    {last && <Records key={`r${last.id}`} r={{ name: "eval-results", one: "Result", many: "Results", search: false, fixed: { run_id: last.id }, empty: "", columns: [{ key: "question", label: "Question" }, { key: "kind", label: "Expected", as: "words" }, { key: "passed", label: "Result", render: (r) => <Badge tone={r.passed ? "bg-mint text-pine-deep" : "bg-rose text-brick"}>{r.passed ? "Right" : "Wrong"}</Badge> }, { key: "detail", label: "Found", render: (r) => r.detail.titles.join(", ") || "Nothing" }] }} />}
    {cur && <><h2>Questions in this set</h2><Records key={cur} r={{ name: "eval-cases", one: "Question", many: "Questions", search: false, fixed: { set_id: cur }, write: "knowledge.write", remove: "knowledge.write", empty: "Add real questions from customers, including some your documents do not answer.", fields: [{ key: "question", label: "Question", type: "area", required: true }, { key: "kind", label: "What should happen", type: "select", options: [["answerable", "Finds the answer"], ["unanswerable", "Finds nothing"], ["conflict", "Notices a conflict"], ["outdated", "Avoids old information"], ["follow_up", "Understands a follow-up"]], initial: "answerable", required: true }, { key: "expected_document_ids", label: "Right documents", type: "refs", from: "documents", show: "title", when: (v) => v.kind !== "unanswerable" }, { key: "expected_text", label: "Words the answer must contain" }, { key: "context", label: "What was said before", when: (v) => v.kind === "follow_up" }, { key: "language", label: "Language", type: "select", options: [["en", "English"], ["hi", "Hindi"], ["hinglish", "Hinglish"], ["bn", "Bengali"]], initial: "en", required: true }], columns: [{ key: "question", label: "Question" }, { key: "kind", label: "Expected", render: (r) => words(r.kind) }, { key: "language", label: "Language" }] }} /></>}</>}</Load>;
}
