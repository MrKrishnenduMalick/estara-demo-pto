"use client";
import { Bars, Stat, StatRow } from "@/components/charts";
import { langName } from "@/components/conversation";
import { Card, Empty, Load, Page } from "@/components/ui";
import { useApi, type Row } from "@/lib/api";
import { num, words } from "@/lib/format";

const s = (v: unknown) => (v == null ? "–" : `${num(Number(v) / 1000, 1)} s`);
export default function P() {
  const q = useApi<Row>("/reports/calls"), lines = useApi<Row>("/voice-lines", { refreshInterval: 10000 });
  return <Page title="Call quality" lead="How the voice desk does, and where it falls short. Last 30 days."><Load q={q}>{(d) => { const v = d.speed, l = d.lengths, total = l.under_3 + l.from_3_to_5 + l.from_5_to_10 + l.over_10; return <>
    <StatRow><Stat label="Silence before an answer" value={s(v.audio_ms.typical_ms)} note={v.audio_ms.n ? `slowest 5% over ${s(v.audio_ms.slow_ms)}, from their last word to sound` : "No calls measured yet"} /><Stat label="Of that, speech" value={s(v.tts_ms.typical_ms)} note="From words ready to sound heard" /><Stat label="Sentences checked" value={num(d.gate.checked)} note={`${num(d.gate.blocked)} stopped before speaking`} /><Stat label="Voice lines" value={lines.data ? `${lines.data.in_use} of ${lines.data.capacity}` : "–"} note={lines.data && !lines.data.set ? "Enter your Rumik plan's limit in Integrations" : `${num(l.waited)} callers waited, ${num(l.turned_away)} asked to be called back`} /></StatRow>
    <div className="grid gap-5 lg:grid-cols-2"><Card title="How long calls last">{total ? <><Bars rows={[["Under 3 minutes", l.under_3], ["3 to 5 minutes", l.from_3_to_5], ["5 to 10 minutes", l.from_5_to_10], ["Over 10 minutes", l.over_10]].map(([label, value]) => ({ label: String(label), value: Number(value), note: `${Math.round((100 * Number(value)) / total)}%` }))} /><p className="mt-4 text-[13px] text-soft">The aim is 3 to 5 minutes. Longer calls are never cut short; near the limit the caller is passed to a colleague or gets a call back.</p></> : <Empty title="No calls yet" />}</Card>
      <Card title="Languages">{d.languages.length ? <Bars rows={d.languages.map((x: Row) => ({ label: langName(x.language), value: x.n }))} /> : <Empty title="No calls yet" />}</Card></div>
    <Card title="What customers worry about">{d.concerns.length ? <Bars rows={d.concerns.map((x: Row) => ({ label: words(x.topic), value: x.n, note: `${x.resolved} settled` }))} /> : <Empty title="No worries recorded" />}</Card>
  </>; }}</Load></Page>;
}
