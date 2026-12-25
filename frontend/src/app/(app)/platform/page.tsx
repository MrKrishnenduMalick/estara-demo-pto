"use client";
import { useState } from "react";
import { Badge, Button, Card, Load, Page, Table, useAction } from "@/components/ui";
import { api, useApi, type Row } from "@/lib/api";
import { day } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const { switchTo } = useSession();
  const q = useApi<Row[]>("/platform/workspaces");
  const [sure, setSure] = useState<string | null>(null);
  const { busy, run } = useAction();
  return <Page title="Platform" lead="All workspaces in this installation. Their contents stay closed unless they give you access."><Card title="Workspaces" flush><Load q={q}>{(d) => <Table head={["Workspace", "People", "Status", ""]}>{d.map((w) => <tr key={w.id}><td className="font-medium">{w.name}<span className="block font-normal text-soft">since {day(w.created_at)}</span></td><td>{w.members}</td><td><Badge>{w.status}</Badge></td><td className="text-right whitespace-nowrap"><Button small onClick={() => switchTo(w.id)}>Open</Button> {w.status === "active" ? sure === w.id ? <Button small kind="danger" disabled={busy} onClick={() => run(async () => { await api("PATCH", `/platform/workspaces/${w.id}`, { status: "suspended" }); setSure(null); await q.reload(); }, "Suspended")}>Yes, suspend</Button> : <Button small onClick={() => setSure(w.id)}>Suspend</Button> : <Button small disabled={busy} onClick={() => run(async () => { await api("PATCH", `/platform/workspaces/${w.id}`, { status: "active" }); await q.reload(); }, "Active again")}>Activate</Button>}</td></tr>)}</Table>}</Load></Card>
</Page>;
}
