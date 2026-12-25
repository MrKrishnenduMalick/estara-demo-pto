"use client";
import { use } from "react";
import { ConversationView } from "@/components/conversation";
import { Badge, Card, Facts, Load, Page, Table } from "@/components/ui";
import { useApi, type Row } from "@/lib/api";
import { secs, when, words } from "@/lib/format";

export default function P({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const q = useApi<Row>(`/r/calls/${id}`, { refreshInterval: (d: Row | undefined) => (d && !d.ended_at ? 3000 : 0) });
  const ev = useApi<Row[]>(`/calls/${id}/events`);
  return <Load q={q}>{(c) => c.conversation_id ? <ConversationView id={c.conversation_id} call={c} /> : <Page title={c.contact_name || c.from_number || "Call"} lead="No conversation took place on this call.">
    <Card title="Call"><Facts items={[["From", c.from_number], ["To", c.to_number], ["Status", <Badge key="s">{c.status}</Badge>], ["Started", when(c.started_at)], ["Length", secs(c.duration_seconds)], ["Waited for a line", c.hold_count ? `${c.hold_count} time${c.hold_count > 1 ? "s" : ""}` : null], ["Reason", c.end_reason]]} /></Card>
    <Card title="What the provider reported" flush><Table head={["Event", "Time"]}>{(ev.data ?? []).map((e, i) => <tr key={i}><td>{words(e.kind)}</td><td>{when(e.created_at)}</td></tr>)}</Table></Card></Page>}</Load>;
}
