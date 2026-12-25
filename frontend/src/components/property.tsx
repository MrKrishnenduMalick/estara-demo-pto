"use client";
import { useState } from "react";
import { api, useApi, type Row } from "@/lib/api";
import { beds, money, when } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { Field } from "./records";
import { Badge, Button, Drawer, Empty, Load, useAction } from "./ui";

export const REQUIREMENT = (cur: string): Field[] => [
  { key: "listing", label: "To", type: "select", options: [["sale", "Buy"], ["rent", "Rent"]], required: true, half: true }, { key: "bedrooms", label: "Bedrooms", type: "number", half: true }, { key: "cities", label: "Cities", type: "list" }, { key: "localities", label: "Areas", type: "list" }, { key: "property_types", label: "Types", type: "list", help: "Apartment, villa, plot, house, studio" },
  { key: "budget", label: `Budget (${cur})`, type: "money", half: true }, { key: "budget_type", label: "Budget is", type: "select", options: [["strict", "Strict: never go over"], ["flexible", "Flexible"]], required: true, half: true }, { key: "stretch_pct", label: "May go over by (%)", type: "number", when: (v) => v.budget_type === "flexible" },
  { key: "ready_to_move", label: "Ready to move in", type: "bool", half: true }, { key: "possession_by", label: "Possession by", type: "date", half: true }, { key: "must", label: "Never compromise on", type: "checks", options: [["localities", "The areas above"]] }, { key: "near", label: "Close to (km)", type: "map", help: "For example: school, 2" }, { key: "purpose", label: "Purpose", half: true }, { key: "financing", label: "Paying by", half: true }];

export function requirementText(r: Row, cur: string) {
  if (!r?.id) return "";
  return [r.listing === "rent" ? "To rent" : "To buy", r.bedrooms != null && `${beds(r.bedrooms, cur)}`, r.property_types?.join(" or "), r.localities?.length && `in ${r.localities.join(" or ")}`, r.cities?.length && (r.localities?.length ? r.cities.join(" or ") : `in ${r.cities.join(" or ")}`), r.budget && `up to ${money(r.budget, r.budget_currency ?? cur, true)}${r.budget_type === "flexible" ? ` (can stretch ${r.stretch_pct ?? 10}%)` : ""}`, r.ready_to_move && "ready to move in", r.possession_by && `by ${r.possession_by}`].filter(Boolean).join(", ");
}

export function Matches({ leadId, data, reload }: { leadId: string; data: Row; reload: () => Promise<unknown> }) {
  const { can } = useSession();
  const [visit, setVisit] = useState<Row | null>(null);
  const { busy, run } = useAction();
  const rel = Object.fromEntries(data.units.map((u: Row) => [u.unit_id, u])), { exact, near } = data.matches;
  const mark = (unit_id: string, relation: string) => run(async () => { await api("POST", `/realestate/leads/${leadId}/units`, { unit_id, relation }); await reload(); });
  const list = (rows: Row[]) => <ul className="divide-y divide-line">{rows.map((m) => <li key={m.unit.id} className="flex flex-wrap items-start justify-between gap-3 py-3"><div className="min-w-0"><p><b className="font-semibold">{m.unit.title}</b> <span className="text-soft">{m.unit.code}</span> {rel[m.unit.id]?.relation === "shortlisted" && <Badge tone="bg-mint text-pine-deep">Shortlisted</Badge>}</p><p>{money(m.unit.price, m.unit.currency, true)}{m.unit.bedrooms != null && `, ${beds(m.unit.bedrooms, m.unit.currency)}`}, {m.unit.locality || m.unit.city}</p>{m.fit.length > 0 && <p className="text-pine">Fits: {m.fit.join(", ")}</p>}{m.miss.length > 0 && <p className="text-ochre">But {m.miss.join("; ")}</p>}</div>{can("crm.write") && <span className="flex gap-2">{rel[m.unit.id]?.relation !== "shortlisted" && <Button small disabled={busy} onClick={() => mark(m.unit.id, "shortlisted")}>Shortlist</Button>}<Button small disabled={busy} onClick={() => mark(m.unit.id, "rejected")}>Not suitable</Button><Button small kind="main" onClick={() => setVisit(m.unit)}>Ask for visit</Button></span>}</li>)}</ul>;
  const no = data.units.filter((u: Row) => u.relation === "rejected");
  return <div className="mt-4">{exact.length ? <><h3>Fits</h3>{list(exact)}</> : near.length ? <><h3>Nothing fits exactly. The closest:</h3>{list(near)}</> : data.requirement.id ? <Empty title="No available property comes close" /> : null}
    {no.length > 0 && <p className="mt-3 text-soft">Not suitable: {no.map((u: Row) => `${u.title}${u.reason ? ` (${u.reason})` : ""}`).join(", ")}</p>}
    {visit && <Slots title={`Visit ${visit.title}`} unitId={visit.id} onClose={() => setVisit(null)} onPick={async (starts_at) => { await api("POST", "/realestate/visits", { lead_id: leadId, unit_id: visit.id, starts_at }); setVisit(null); await reload(); }} done="Visit requested. Confirm it under Site visits." />}</div>;
}
export function Slots({ title, unitId, onClose, onPick, done }: { title: string; unitId: string; onClose: () => void; onPick: (at: string) => Promise<unknown>; done: string }) {
  const q = useApi<Row[]>(`/realestate/units/${unitId}/slots`);
  const { busy, run } = useAction();
  return <Drawer title={title} onClose={onClose}><p className="mb-4 text-soft">Open times in the next two weeks. Visiting hours are in Settings.</p><Load q={q}>{(d) => d.length ? <ul className="grid gap-2 sm:grid-cols-2">{d.map((s) => <li key={s.id}><Button className="w-full" disabled={busy} onClick={() => run(() => onPick(s.starts_at), done)}>{when(s.starts_at)}</Button></li>)}</ul> : <Empty title="No open times" />}</Load></Drawer>;
}
