"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { RecordForm, type Field } from "@/components/records";
import { Button, Card, Label, Load, Page, Tabs, useAction, useToast } from "@/components/ui";
import { api, useApi, type Row } from "@/lib/api";
import { words } from "@/lib/format";
import { useSession } from "@/lib/session";

const DAYS: [string, string][] = [["0", "Mon"], ["1", "Tue"], ["2", "Wed"], ["3", "Thu"], ["4", "Fri"], ["5", "Sat"], ["6", "Sun"]];
const LAW: Row = { IN: "Digital Personal Data Protection Act and Rules, and TRAI rules on commercial calls and messages", US: "federal and state recording laws (some states need everyone's consent), TCPA and CAN-SPAM", AE: "the federal data protection law (PDPL) and telephone-marketing rules", GB: "UK GDPR, the Data Protection Act 2018 and PECR", AU: "the Privacy Act, the Spam Act and state listening-device laws" };
const yes = (key: string, label: string, help?: string): Field => ({ key, label, type: "bool", required: true, help });
function Settings() {
  const { ws, can } = useSession();
  const [tab, setTab] = useState(useSearchParams().get("tab") ?? "g");
  const w = can("settings.manage");
  return <Page title="Settings"><Tabs value={tab} onChange={setTab} tabs={[["g", "General"], ["c", "Calls and consent"], ["f", "Follow-up"], ["r", "Data retention"], ["s", "Lead scoring"]]} />
    {tab === "g" && <Group w={w} title="Workspace" top={["name"]} fields={[{ key: "name", label: "Business name", required: true }, { key: "company.name", label: "Name used in messages", help: "The business name above if empty" }, { key: "visit_hours.days", label: "Visiting days", type: "checks", options: DAYS }, { key: "visit_hours.from", label: "Visits from", type: "time", half: true }, { key: "visit_hours.to", label: "Last visit before", type: "time", half: true }, { key: "visit_hours.every_minutes", label: "Minutes between visits", type: "number", half: true }, { key: "visit_hours.capacity", label: "Customers at a time", type: "number", half: true }]} base={{ company: {}, visit_hours: { days: [0, 1, 2, 3, 4, 5, 6], from: "11:00", to: "18:00", every_minutes: 60, capacity: 2 } }} note={`Time zone ${ws.timezone}, currency ${ws.currency}. These are fixed when the workspace is created. New visiting hours apply to times not yet offered.`} />}
    {tab === "c" && <Group w={w} title="What callers are told" fields={[yes("compliance.disclose_transcript", "Say that the call is written down"), yes("compliance.ask_transcription", "Say that they may refuse", "If they refuse, their words are deleted after the call. What they asked you to arrange is kept."), { key: "compliance.text", label: "Your own wording (language: en, hi, hinglish or bn)", type: "pairs", help: "Replaces the standard sentence in that language. Keep saying that it is an AI assistant." }, { key: "compliance.reviewed_by", label: "Reviewed by (lawyer or compliance officer)", half: true }, { key: "compliance.reviewed_on", label: "Reviewed on", type: "date", half: true }]} base={{ compliance: { disclose_transcript: true, ask_transcription: true, text: {} } }} note={`Every caller is first told that they are speaking with an AI assistant; that cannot be switched off. Recording starts only after a clear yes on the call. Have your lawyer check these settings against ${LAW[ws.country]}. They are a starting point, not legal advice.`} />}
    {tab === "f" && <Group w={w} title="Messages after a call" fields={[yes("follow_up.enabled", "Send follow-up messages"), { key: "follow_up.max_attempts", label: "Most messages (1 to 5)", type: "number", required: true, half: true, help: "After that a person takes over" }, { key: "follow_up.gap_hours", label: "Hours between them", type: "number", required: true, half: true }, { key: "follow_up.from", label: "Not before", type: "time", half: true }, { key: "follow_up.to", label: "Not after", type: "time", half: true }, { key: "follow_up.reminder_hours", label: "Remind before a visit (hours)", type: "number", required: true, half: true }, ...(["US", "AU"].includes(ws.country) ? [{ ...yes("follow_up.sms_fallback", "Use SMS when WhatsApp and email are not possible"), half: true }] : [])]} base={{ follow_up: { enabled: true, max_attempts: 3, gap_hours: 24, from: "10:00", to: "19:00", reminder_hours: 24, sms_fallback: true } }} note="Messages go only to people who agreed to that channel, using approved templates. STOP or unsubscribe ends them at once. Any reply goes to a person." />}
    {tab === "r" && <Group w={w} title="How long to keep things" fields={[{ key: "retention.recording_days", label: "Recordings (days)", type: "number", help: "90 if empty" }, { key: "retention.transcripts_days", label: "Conversations and transcripts (days)", type: "number", help: "Kept until you delete them if empty" }]} base={{}} note="Deleted for good when the time runs out." />}
    {tab === "s" && <Scoring w={w} />}</Page>;
}
export default function P() { return <Suspense><Settings /></Suspense>; }
function Group({ title, fields, base, note, w, top = [] }: { title: string; fields: Field[]; base: Row; note?: string; w: boolean; top?: string[] }) {
  const { ws } = useSession();
  const toast = useToast();
  const cur: Row = { ...base, ...ws.settings };
  for (const k of Object.keys(base)) if (typeof base[k] === "object" && !Array.isArray(base[k])) cur[k] = { ...base[k], ...(ws.settings[k] ?? {}) };
  const get = (k: string) => { if (top.includes(k)) return ws[k]; const [a, b] = k.split("."); const v = b ? cur[a!]?.[b] : cur[a!]; return v; };
  return <Card title={title} className="max-w-2xl">{note && <p className="mb-4 text-soft">{note}</p>}<fieldset disabled={!w}><RecordForm submit="Save" fields={fields} initial={{ id: "x", ...Object.fromEntries(fields.map((f) => [f.key, get(f.key)])) }} onSave={async (v) => { const body: Row = {}, s: Row = {}; for (const [k, x] of Object.entries(v)) { if (top.includes(k)) { body[k] = x; continue; } const [a, b] = k.split("."); if (b) s[a!] = { ...(s[a!] ?? cur[a!] ?? {}), [b]: x }; else s[a!] = x; } await api("PATCH", "/workspace", { ...body, ...(Object.keys(s).length ? { settings: s } : {}) }); toast("Saved"); setTimeout(() => location.reload(), 500); }} /></fieldset></Card>;
}
function Scoring({ w }: { w: boolean }) {
  const q = useApi<Row>("/score-model");
  return <Load q={q}>{(m) => <ScoreForm key={m.version} m={m} w={w} reload={q.reload} />}</Load>;
}
function ScoreForm({ m, w, reload }: { m: Row; w: boolean; reload: () => Promise<unknown> }) {
  const [v, set] = useState<Record<string, number>>(() => Object.fromEntries(m.available.map((k: string) => [k, m.weights[k] ?? 0])));
  const [t, setT] = useState(m.thresholds as { hot: number; warm: number });
  const { busy, run } = useAction();
  const sum = Object.values(v).reduce((a, b) => a + b, 0);
  return <Card title="What makes a lead hot" className="max-w-2xl"><p className="mb-4 text-soft">Points for each part. Every score shows how it was reached. Saving makes a new version and scores open leads again.</p><form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void run(async () => { await api("PUT", "/score-model", { weights: v, ...t }); await reload(); }, "Saved. Scores are being worked out again."); }}>{Object.entries(v).map(([k, x]) => <label key={k} className="grid grid-cols-[1fr_1.4fr_48px] items-center gap-3"><span>{words(k)}</span><input type="range" min="0" max="50" className="accent-pine" disabled={!w} value={x} onChange={(e) => set({ ...v, [k]: Number(e.target.value) })} /><b className="text-right font-semibold">{x}</b></label>)}<p className="text-soft">{sum} points in all. Bands use the share of points reached.</p><div className="grid grid-cols-2 gap-3"><Label label="Hot from (%)"><input className="field" type="number" min="2" max="100" disabled={!w} value={t.hot} onChange={(e) => setT({ ...t, hot: Number(e.target.value) })} /></Label><Label label="Warm from (%)"><input className="field" type="number" min="1" max="99" disabled={!w} value={t.warm} onChange={(e) => setT({ ...t, warm: Number(e.target.value) })} /></Label></div>{w && <Button type="submit" kind="main" disabled={busy || !sum || t.warm >= t.hot}>Save scoring</Button>}</form></Card>;
}
