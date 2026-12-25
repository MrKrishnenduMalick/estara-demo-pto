"use client";
import { ArrowDown, ArrowUp } from "lucide-react";
import { useState } from "react";
import { RecordForm, type Field } from "@/components/records";
import { Badge, Button, Card, Drawer, Empty, Load, Page, Table, useAction } from "@/components/ui";
import { api, useApi, type Row } from "@/lib/api";
import { ago, num, when, words } from "@/lib/format";

const FIELDS: Field[] = [
  { key: "provider", label: "Provider", type: "select", required: true, options: [["groq", "Groq"], ["openai", "OpenAI"], ["gemini", "Google Gemini"]], half: true }, { key: "label", label: "Name", required: true, half: true },
  { key: "api_key", label: "API key", help: "Stored encrypted. Leave empty to keep the saved key." },
  { key: "account_label", label: "Account", required: true, initial: "default", help: "Keys from the same provider account share one rate limit. Give them the same account name, and use another account for real backup." },
  { key: "models", label: "Models, best first", type: "list", help: "For example openai/gpt-oss-120b on Groq. The second is tried if the first is unavailable." }, { key: "embedding_model", label: "Embedding model", help: "Only for searching knowledge by meaning: text-embedding-3-small (OpenAI) or gemini-embedding-001. Groq has none." },
  { key: "rpm_limit", label: "Requests a minute", type: "number", half: true }, { key: "tpm_limit", label: "Tokens a minute", type: "number", half: true }, { key: "enabled", label: "In use", type: "bool", initial: true, required: true },
];
export default function P() {
  const q = useApi<Row[]>("/llm/slots", { refreshInterval: 20000 }), log = useApi<{ items: Row[] }>("/r/llm-requests?outcome=failed&limit=15");
  const [open, setOpen] = useState<Row | null>(null);
  const [res, setRes] = useState<Record<number, Row[]>>({});
  const { busy, run } = useAction();
  const free = Array.from({ length: 10 }, (_, i) => i + 1).find((n) => !q.data?.some((s) => s.slot_no === n));
  const move = (i: number, d: number) => run(async () => { const ids = q.data!.map((s) => s.id); [ids[i], ids[i + d]] = [ids[i + d], ids[i]]; await api("POST", "/llm/order", { slot_ids: ids }); await q.reload(); });
  return <Page title="AI models" lead="Up to ten keys, tried from the top. If one is limited or down, the next takes over in the middle of the conversation." action={free && <Button kind="main" onClick={() => setOpen({ slot_no: free, account_label: "default", enabled: true })}>Add key</Button>}>
    <Card flush><Load q={q}>{(d) => d.length ? <ol className="divide-y divide-line">{d.map((s, i) => <li key={s.id} className="px-5 py-4"><div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <span className="flex flex-col"><button aria-label="Move up" disabled={!i || busy} onClick={() => move(i, -1)} className="disabled:opacity-25"><ArrowUp size={16} /></button><button aria-label="Move down" disabled={i === d.length - 1 || busy} onClick={() => move(i, 1)} className="disabled:opacity-25"><ArrowDown size={16} /></button></span>
      <div className="min-w-0 flex-1"><p className="font-semibold">{s.label} <span className="font-normal text-soft">{words(s.provider)}, account {s.account_label}, key {s.key_hint}</span></p><p className="text-soft">{s.models.join(", then ") || "Embeddings only"}{s.embedding_model && ` · searches with ${s.embedding_model}`}</p></div>
      {s.enabled ? <Badge>{s.health}</Badge> : <Badge tone="bg-wash text-soft">Off</Badge>}<Button small disabled={busy} onClick={() => run(async () => { const r = await api("POST", `/llm/slots/${s.slot_no}/test`); setRes((x) => ({ ...x, [s.slot_no]: r.results })); await q.reload(); })}>Test</Button><Button small onClick={() => setOpen(s)}>Edit</Button></div>
      {(s.last_error || s.last_used_at) && <p className="mt-1.5 pl-8 text-[13px] text-soft">{s.last_error && <span className="text-brick">{s.last_error}. </span>}{s.last_used_at && `Last worked ${ago(s.last_used_at)}.`}</p>}
      {res[s.slot_no]?.map((r) => <p key={r.model} className={`mt-1 pl-8 text-[13px] ${r.ok ? "text-pine" : "text-brick"}`}>{r.model}: {r.ok ? `answered${r.first_token_ms ? ` in ${r.first_token_ms} ms` : ""}` : r.error}</p>)}</li>)}</ol> : <Empty title="No keys yet" action={<Button kind="main" onClick={() => setOpen({ slot_no: 1, account_label: "default", enabled: true })}>Add key</Button>}>Start with a Groq key. Add one from a second provider so calls continue when the first is busy.</Empty>}</Load></Card>
    <Card title="Recent failures" flush><Load q={log}>{(d) => d.items.length ? <Table head={["When", "Model", "Problem", { label: "After", right: true }]}>{d.items.map((x) => <tr key={x.id}><td>{when(x.created_at)}</td><td>{words(x.provider)}, {x.model}</td><td>{words(x.error_kind)}</td><td className="text-right">{num(x.total_ms)} ms</td></tr>)}</Table> : <Empty title="No failures" />}</Load></Card>
    {open && <Drawer title={open.id ? `Edit ${open.label}` : "Add key"} onClose={() => setOpen(null)}><RecordForm fields={FIELDS} initial={open} submit="Save key" onSave={async (v) => { const base = Object.fromEntries(["slot_no", "provider", "label", "account_label", "models", "embedding_model", "priority", "enabled", "rpm_limit", "tpm_limit"].filter((k) => open[k] != null).map((k) => [k, open[k]])); const b = { ...base, ...v }; await api("PUT", "/llm/slots", { ...b, api_key: v.api_key || null }); setOpen(null); await q.reload(); }} onDelete={open.id ? async () => { await api("DELETE", `/llm/slots/${open.slot_no}`); setOpen(null); await q.reload(); } : undefined} /></Drawer>}
  </Page>;
}
