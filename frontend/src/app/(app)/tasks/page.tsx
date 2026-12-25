"use client";
import { Records } from "@/components/records";
import { Button, cx, Go, Page, useAction } from "@/components/ui";
import { api, type Row } from "@/lib/api";
import { when } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function P() {
  const { can, ws } = useSession();
  const { busy, run } = useAction();
  return <Page title="Tasks" lead="Work for your team: from calls, from follow-up that needs a person, and your own. The person assigned is reminded when one is due."><Records r={{ name: "tasks", one: "Task", many: "Tasks", write: "crm.write", remove: "crm.write", empty: "When an agent promises a call back, the task appears here.", filters: [{ key: "status", label: "Status", options: ["open", "in_progress", "done", "cancelled"] }, { key: "assignee_id", label: "Assigned to", type: "ref", from: "members", show: "full_name" }, { key: "kind", label: "Type", options: ["follow_up", "callback", "handover", "to_do"] }],
    fields: [{ key: "title", label: "What to do", required: true }, { key: "contact_id", label: "Contact", type: "ref", from: "contacts", show: "full_name", onlyNew: true }, { key: "due_at", label: "Due", type: "datetime" }, { key: "assignee_id", label: "Assigned to", type: "ref", from: "members", show: "full_name", initial: ws.membership_id }, { key: "kind", label: "Type", type: "select", options: ["follow_up", "callback", "to_do"], initial: "follow_up", required: true, half: true }, { key: "status", label: "Status", type: "select", options: ["open", "in_progress", "done", "cancelled"], initial: "open", required: true, half: true }, { key: "note", label: "Note", type: "area" }],
    columns: [{ key: "title", label: "Task", render: (r) => <span className={cx(r.status === "done" && "text-soft line-through")}>{r.title}{r.requested_time && <span className="block font-normal text-soft">They said “{r.requested_time}”</span>}</span> }, { key: "contact_name", label: "Contact", render: (r) => r.contact_id ? <Go href={`/contacts/${r.contact_id}`}>{r.contact_name || "Unnamed"}</Go> : "–" }, { key: "due_at", label: "Due", render: (r) => <span className={cx(["open", "in_progress"].includes(r.status) && r.due_at && r.due_at < new Date().toISOString() && "font-medium text-brick")}>{when(r.due_at)}</span> }, { key: "assignee_name", label: "Assigned to" }, { key: "status", label: "Status", as: "badge" }],
    actions: (r: Row, reload) => can("crm.write") && ["open", "in_progress"].includes(r.status) && <Button small disabled={busy} onClick={() => run(async () => { await api("PATCH", `/r/tasks/${r.id}`, { status: "done" }); reload(); }, "Done")}>Done</Button> }} /></Page>;
}
