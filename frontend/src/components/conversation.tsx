"use client";
import { useState } from "react";
import { useApi, type Row } from "@/lib/api";
import { ago, num, secs, when, words } from "@/lib/format";
import { Badge, Card, cx, Empty, Facts, Go, Load, Page, Tabs } from "./ui";

const LANG: Row = { en: "English", hi: "Hindi", hinglish: "Hinglish", bn: "Bengali" };
export const langName = (k: string) => LANG[k] ?? k;
const show = (v: unknown) => (Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : typeof v === "number" ? num(v, 2) : String(v));

export function Turns({ turns }: { turns: Row[] }) {
  return <ol className="space-y-3">{turns.map((t) => <li key={`${t.turn_no}${t.role}`} className={cx("max-w-[85%] rounded-2xl px-4 py-2.5", t.role === "user" ? "bg-wash" : "ml-auto bg-mint")}><span className="block text-[13px] text-soft">{t.role === "user" ? "Customer" : "Agent"}{t.interrupted && ", interrupted"}</span><span lang={t.language === "bn" ? "bn" : t.language === "hi" ? "hi" : undefined}>{t.text}</span></li>)}</ol>;
}

export function ConversationView({ id, call }: { id: string; call?: Row }) {
  const q = useApi<Row>(`/conversations/${id}/detail`, { refreshInterval: (d: Row | undefined) => (d?.conversation.status === "active" ? 2500 : 0) });
  const [tab, setTab] = useState("talk");
  return <Load q={q}>{(d) => { const c = d.conversation, live = c.status === "active"; return <Page title={<>{c.contact_name || "Unknown caller"} {live && <Badge tone="bg-rose text-brick">Live</Badge>}</>} lead={`${words(c.channel)} conversation with ${c.agent_name}, ${when(c.created_at)}`} action={c.contact_id && <Go href={`/contacts/${c.contact_id}`}>Open contact</Go>}>
    <div className="grid gap-5 lg:grid-cols-[1.7fr_1fr]">
      <Card flush className="self-start"><div className="px-2"><Tabs value={tab} onChange={setTab} tabs={[["talk", "Transcript"], ["actions", `Actions (${d.tools.length})`], ["evidence", `Evidence (${d.evidence.length})`], ["blocked", `Stopped (${d.blocked.length})`], ["models", "Models"]]} /></div><div className="p-5">
        {tab === "talk" && <Turns turns={d.turns} />}
        {tab === "actions" && (d.tools.length ? <ul className="space-y-4">{d.tools.map((t: Row, i: number) => <li key={i}><p className="flex flex-wrap items-center gap-2"><b className="font-semibold">{words(t.tool)}</b><Badge>{t.status}</Badge><span className="text-soft">turn {t.turn_no}{t.ms != null && `, ${t.ms} ms`}</span></p>{t.error && <p className="text-brick">{t.error}</p>}<details className="mt-1"><summary className="text-soft">Request and result</summary><pre className="mt-1 max-h-60 overflow-auto rounded-lg bg-wash p-3 text-[13px] whitespace-pre-wrap">{JSON.stringify({ request: t.arguments, result: t.result }, null, 2)}</pre></details></li>)}</ul> : <Empty title="No actions were taken" />)}
        {tab === "evidence" && (d.evidence.length ? <ul className="space-y-3">{d.evidence.map((e: Row, i: number) => <li key={i} className="border-b border-line pb-3 last:border-0"><p className="font-medium">{e.kind === "passage" ? e.source : words(e.source)} <span className="font-normal text-soft">turn {e.turn_no}</span></p><p className="mt-0.5 line-clamp-6 whitespace-pre-wrap">{e.content}</p></li>)}</ul> : <Empty title="Nothing was looked up">The agent did not need any facts in this conversation.</Empty>)}
        {tab === "blocked" && (d.blocked.length ? <><p className="mb-3 text-soft">The model wrote these, but nothing backed them, so the customer never heard them.</p><ul className="space-y-3">{d.blocked.map((b: Row, i: number) => <li key={i}><p>“{b.sentence}”</p><p className="text-soft">Turn {b.turn_no}: {b.claims.map((x: Row) => `${words(x.kind.replace("feature:", ""))} (${x.text})`).join(", ")}</p></li>)}</ul></> : <Empty title="Nothing was stopped" />)}
        {tab === "models" && <ul className="divide-y divide-line">{d.models.map((m: Row, i: number) => <li key={i} className="flex flex-wrap justify-between gap-2 py-2"><span>{words(m.provider)}, {m.model} <span className="text-soft">{m.purpose}{m.turn_no != null && `, turn ${m.turn_no}`}</span></span><span>{m.outcome === "ok" ? `${num(m.first_token_ms)} ms to first word, ${num(m.tokens_in + m.tokens_out)} tokens` : <span className="text-brick">{words(m.error_kind)}</span>}</span></li>)}</ul>}
      </div></Card>
      <div className="space-y-5">
        <Card title="Summary"><p>{c.summary ?? (live ? "Written when the conversation ends." : "Being written…")}</p>{c.outcome && <div className="mt-4"><Facts items={[["Wants", c.outcome.intent], ["Mood", c.outcome.sentiment && words(c.outcome.sentiment)], ["Next step", c.outcome.next_step], ["Written by", c.outcome.written_by === "rules" ? "Fixed rules (no model answered)" : "AI model"]]} /></div>}</Card>
        {call && <Card title="Call"><Facts items={[["From", call.from_number], ["To", call.to_number], ["Status", <Badge key="s">{call.status}</Badge>], ["Length", secs(call.duration_seconds)], ["Ended because", call.end_reason], ["Provider", words(call.provider)], ["Told it is an AI", call.disclosed_at ? when(call.disclosed_at) : "Not heard to the end"], ["Waited for a line", call.hold_count ? `${call.hold_count} time${call.hold_count > 1 ? "s" : ""}` : null]]} />{call.recording?.file_id && <audio className="mt-4 w-full" controls preload="none" src={`/api/v1/files/${call.recording.file_id}`}>Recording</audio>}{call.recording?.status === "deleted" && <p className="mt-3 text-soft">The recording was deleted when its time ran out.</p>}</Card>}
        <Card title="What they want">{d.memory.length ? <Facts items={d.memory.map((m: Row) => [m.label, <span key={m.id} className={cx(m.status !== "active" && "text-soft line-through")} title={m.quote ? `“${m.quote}”` : undefined}>{show(m.value)}{m.origin === "inferred" && <span className="text-soft"> (guessed)</span>}</span>])} /> : <p className="text-soft">Nothing recorded yet.</p>}</Card>
        {d.concerns.length > 0 && <Card title="Worries">{d.concerns.map((x: Row) => <div key={x.id} className="mb-3 last:mb-0"><p>{x.description} {x.resolved && <Badge tone="bg-mint text-pine-deep">Settled</Badge>}</p><p className="text-soft">“{x.quote}”</p></div>)}</Card>}
        {d.handovers.map((h: Row) => <Card key={h.id} title="Handover"><Facts items={[["Reason", h.reason], ["Status", <Badge key="s">{h.status}</Badge>], ["Summary", h.summary], ["Still open", h.open_questions.join("; ")], ["Asked", ago(h.created_at)]]} /></Card>)}
      </div>
    </div></Page>; }}</Load>;
}
