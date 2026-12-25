"use client";
import { useState } from "react";
import { Button, Card, Empty, Go, Load, Page, useAction } from "@/components/ui";
import { api, useApi, type Row } from "@/lib/api";
import { useSession } from "@/lib/session";

export default function P() {
  const { can } = useSession();
  const q = useApi<Row[]>("/duplicates");
  const [keep, setKeep] = useState<Record<string, string>>({});
  const { busy, run } = useAction();
  return <Page title="Shared numbers" lead="Contacts with the same phone or email. Families and offices share numbers, so nothing is merged for you."><Load q={q}>{(d) => d.length ? <div className="grid gap-5 md:grid-cols-2">{d.map((g) => { const k = keep[g.value] ?? g.contacts[0].id; return <Card key={g.value} title={g.value}><fieldset className="space-y-2"><legend className="mb-2 text-soft">Same person? Choose the record to keep.</legend>{g.contacts.map((c: Row) => <div key={c.id} className="flex items-center gap-2"><input type="radio" id={c.id + g.value} name={g.value} className="size-4 accent-pine" checked={k === c.id} onChange={() => setKeep({ ...keep, [g.value]: c.id })} /><label htmlFor={c.id + g.value}>{c.name || "Unnamed"}</label><span className="ml-auto flex gap-3"><Go href={`/contacts/${c.id}`}>Open</Go>{c.id !== k && can("crm.delete") && <Button small disabled={busy} onClick={() => run(async () => { await api("POST", "/contacts/merge", { keep: k, drop: c.id }); await q.reload(); }, "Merged")}>Merge into chosen</Button>}</span></div>)}</fieldset></Card>; })}</div> : <Card><Empty title="No shared numbers" /></Card>}</Load></Page>;
}
