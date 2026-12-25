"use client";
import Link from "next/link";
import { Records } from "@/components/records";
import { Page } from "@/components/ui";

export default function P() {
  return <Page title="Voice agents" lead="Each agent has its own personality, knowledge, voice and permitted actions."><Records r={{ name: "agents", one: "Voice agent", many: "Voice agents", search: false, write: "agents.write", href: (r) => `/agents/${r.id}`, empty: "Create an agent, connect an AI model, then talk to it here before giving it a phone number.",
    fields: [{ key: "name", label: "Name", required: true, help: "Customers hear this name" }, { key: "first_message", label: "First words", type: "area", required: true, help: "For example: Thank you for calling Lake Homes. How can I help with your home search? That it is an AI assistant is said first, by itself." }, { key: "goal", label: "Goal", type: "area" }],
    columns: [{ key: "name", label: "Name" }, { key: "goal", label: "Goal", render: (r) => <span className="line-clamp-2 max-w-md">{r.goal || "–"}</span> }, { key: "active", label: "On" }, { key: "version", label: "Version" }, { key: "updated_at", label: "Changed", as: "when" }] }} /><p className="text-soft">Agents answer through the models in <Link className="link" href="/models">AI models</Link>.</p></Page>;
}
