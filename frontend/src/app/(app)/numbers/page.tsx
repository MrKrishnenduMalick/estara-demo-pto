"use client";
import { useState } from "react";
import { Records } from "@/components/records";
import { Card, Page, Tabs } from "@/components/ui";

const DAYS: [string, string][] = [["0", "Mon"], ["1", "Tue"], ["2", "Wed"], ["3", "Thu"], ["4", "Fri"], ["5", "Sat"], ["6", "Sun"]];
export default function P() {
  const [tab, setTab] = useState("n");
  return <Page title="Phone numbers" lead="Which agent answers each number, and when calls go to a person instead."><Tabs value={tab} onChange={setTab} tabs={[["n", "Phone numbers"], ["r", "Routing rules"]]} />
    {tab === "n" ? <Records r={{ name: "phone-numbers", one: "Number", many: "Numbers", search: false, write: "integrations.manage", remove: "integrations.manage", empty: "Connect a telephony provider in Integrations, then add the number you bought from it.",
      fields: [{ key: "number", label: "Number with country code", required: true, help: "For example +913345000000" }, { key: "integration_id", label: "Telephony connection", type: "ref", from: "integrations-telephony", show: "label", required: true }, { key: "agent_id", label: "Agent that answers", type: "ref", from: "agents" }, { key: "label", label: "Name for this number" }, { key: "active", label: "In use", type: "bool", initial: true }],
      columns: [{ key: "number", label: "Number" }, { key: "label", label: "Name" }, { key: "provider", label: "Provider", as: "words" }, { key: "agent", label: "Agent" }, { key: "active", label: "In use" }] }} />
      : <><Card><p className="text-soft">Rules are read from the top. The first that fits the day and time decides; if none fits, the number&apos;s own agent answers.</p></Card><Records r={{ name: "routing-rules", one: "Rule", many: "Rules", search: false, write: "integrations.manage", remove: "integrations.manage", empty: "Without rules, the agent set on each number always answers.", filters: [{ key: "phone_number_id", label: "Number", type: "ref", from: "phone-numbers", show: "number" }],
        fields: [{ key: "phone_number_id", label: "Number", type: "ref", from: "phone-numbers", show: "number", required: true }, { key: "position", label: "Order", type: "number", initial: 0 }, { key: "days", label: "Days", type: "checks", options: DAYS, initial: [0, 1, 2, 3, 4, 5, 6] }, { key: "from_time", label: "From", type: "time", initial: "00:00", half: true }, { key: "to_time", label: "To", type: "time", initial: "23:59", half: true }, { key: "action", label: "Then", type: "select", options: [["agent", "An agent answers"], ["transfer", "Ring a person"], ["reject", "Do not answer"]], required: true }, { key: "agent_id", label: "Agent", type: "ref", from: "agents", when: (v) => v.action === "agent" }, { key: "transfer_number", label: "Person's number", when: (v) => v.action === "transfer" }],
        columns: [{ key: "position", label: "Order" }, { key: "days", label: "Days", render: (r) => r.days.length === 7 ? "Every day" : r.days.map((d: number) => DAYS[d]![1]).join(", ") }, { key: "t", label: "Time", render: (r) => `${r.from_time.slice(0, 5)} to ${r.to_time.slice(0, 5)}` }, { key: "action", label: "Then", render: (r) => r.action === "agent" ? "Agent answers" : r.action === "transfer" ? `Ring ${r.transfer_number}` : "Not answered" }] }} /></>}
  </Page>;
}
