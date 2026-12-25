"use client";
import { Download, Plus, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { api, ApiError, query, refreshAll, useApi, type Row } from "@/lib/api";
import { day, fromLocalInput, money, num, toLocalInput, when, words } from "@/lib/format";
import { useSession } from "@/lib/session";
import { Badge, Button, cx, Drawer, Empty, Failed, Label, Loading, Table, useAction, useToast } from "./ui";

export type Field = {
  key: string; label: string; type?: "text" | "area" | "number" | "money" | "date" | "datetime" | "select" | "bool" | "ref" | "refs" | "list" | "map" | "pairs" | "checks" | "time";
  options?: (string | [string, string])[]; from?: string; show?: string; required?: boolean; help?: string; initial?: unknown; half?: boolean; onlyNew?: boolean; when?: (v: Row) => boolean;
};
export type Column = { key: string; label: string; as?: "badge" | "money" | "short" | "day" | "when" | "num" | "words"; right?: boolean; render?: (r: Row) => React.ReactNode };
export type Resource = {
  name: string; one: string; many: string; columns: Column[]; fields?: Field[]; filters?: Field[]; search?: boolean; write?: string; remove?: string; add?: boolean; edit?: boolean;
  href?: (r: Row) => string; empty: string; fixed?: Row; exportable?: boolean; actions?: (r: Row, reload: () => void) => React.ReactNode; order?: string;
};

export function cell(c: Column, r: Row, currency = "INR") {
  if (c.render) return c.render(r);
  const v = r[c.key];
  if (v == null || v === "") return <span className="text-soft">–</span>;
  switch (c.as) {
    case "badge": return <Badge>{String(v)}</Badge>;
    case "money": return money(v, r.currency ?? currency);
    case "short": return money(v, r.currency ?? currency, true);
    case "day": return day(v);
    case "when": return when(v);
    case "num": return num(v, 2);
    case "words": return words(v);
    default: return typeof v === "boolean" ? (v ? "Yes" : "No") : Array.isArray(v) ? v.join(", ") || "–" : String(v);
  }
}

const label = (r: Row, show?: string) => String(r[show ?? "name"] ?? r.title ?? r.label ?? r.full_name ?? r.code ?? r.number ?? r.email ?? r.id) || "Unnamed";
const REFS: Record<string, string> = { members: "/members", contacts: "/r/contacts?limit=500", "integrations-telephony": "/integrations", "integrations-ads": "/integrations" };
export function useRef_(from?: string) {
  const { data } = useApi<Row | Row[]>(from ? (REFS[from] ?? `/r/${from}?limit=500`) : null);
  return useMemo(() => {
    const rows = Array.isArray(data) ? data : ((data as Row)?.items as Row[]) ?? [];
    const kind = from?.split("integrations-")[1];
    return kind ? rows.filter((r) => r.kind === kind).map((r) => ({ ...r, label: `${words(r.provider)}, ${r.label}` })) : rows;
  }, [data, from]);
}
function RefInput({ f, value, onChange }: { f: Field; value: unknown; onChange: (v: unknown) => void }) {
  const rows = useRef_(f.from);
  if (f.type === "refs") {
    const on = new Set((value as string[]) ?? []);
    return <div className="max-h-44 overflow-y-auto rounded-lg border border-line p-2">{rows.length ? rows.map((r) => <label key={r.id} className="flex items-center gap-2 rounded px-1.5 py-1 hover:bg-wash"><input type="checkbox" className="size-4 accent-pine" checked={on.has(r.id)} onChange={(e) => { const n = new Set(on); if (e.target.checked) n.add(r.id); else n.delete(r.id); onChange([...n]); }} />{label(r, f.show)}</label>) : <p className="px-1.5 text-soft">Nothing to choose yet</p>}</div>;
  }
  return <select className="field" value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value || null)} required={f.required}><option value="">{f.required ? "Choose…" : "None"}</option>{rows.map((r) => <option key={r.id} value={r.id}>{label(r, f.show)}</option>)}</select>;
}

export function Input({ f, value, onChange }: { f: Field; value: unknown; onChange: (v: unknown) => void }) {
  const p = { className: "field", required: f.required };
  switch (f.type) {
    case "area": return <textarea {...p} rows={4} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />;
    case "number": case "money": return <input {...p} type="number" step="any" inputMode="decimal" value={(value as number) ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />;
    case "date": return <input {...p} type="date" value={String(value ?? "").slice(0, 10)} onChange={(e) => onChange(e.target.value || null)} />;
    case "time": return <input {...p} type="time" value={String(value ?? "").slice(0, 5)} onChange={(e) => onChange(e.target.value || null)} />;
    case "datetime": return <input {...p} type="datetime-local" value={toLocalInput(value)} onChange={(e) => onChange(fromLocalInput(e.target.value))} />;
    case "bool": return <select {...p} value={value == null ? "" : value ? "1" : "0"} onChange={(e) => onChange(e.target.value === "" ? null : e.target.value === "1")}>{!f.required && value == null && <option value="">Not set</option>}<option value="1">Yes</option><option value="0">No</option></select>;
    case "select": return <select {...p} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value || null)}>{(!f.required || value == null) && <option value="">{f.required ? "Choose…" : "None"}</option>}{f.options!.map((o) => { const [v, l] = Array.isArray(o) ? o : [o, words(o)]; return <option key={v} value={v}>{l}</option>; })}</select>;
    case "checks": { const on = (value as (string | number)[]) ?? []; return <div className="flex flex-wrap gap-x-4 gap-y-1.5">{f.options!.map((o) => { const [v, l] = Array.isArray(o) ? o : [o, words(o)]; const key = /^\d+$/.test(v) ? Number(v) : v; return <label key={v} className="flex items-center gap-1.5"><input type="checkbox" className="size-4 accent-pine" checked={on.includes(key)} onChange={(e) => onChange(e.target.checked ? [...on, key] : on.filter((x) => x !== key))} />{l}</label>; })}</div>; }
    case "ref": case "refs": return <RefInput f={f} value={value} onChange={onChange} />;
    case "list": return <ListInput value={value} onChange={onChange} required={f.required} />;
    case "pairs": case "map": return <PairsInput value={value} onChange={onChange} numeric={f.type === "map"} />;
    default: return <input {...p} type="text" value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />;
  }
}
function ListInput({ value, onChange, required }: { value: unknown; onChange: (v: unknown) => void; required?: boolean }) {
  const [t, setT] = useState(() => ((value as string[]) ?? []).join(", "));
  return <input className="field" required={required} value={t} placeholder="Separate with commas" onChange={(e) => { setT(e.target.value); onChange(e.target.value.split(",").map((s) => s.trim()).filter(Boolean)); }} />;
}
function PairsInput({ value, onChange, numeric }: { value: unknown; onChange: (v: unknown) => void; numeric?: boolean }) {
  const [rows, setRows] = useState<[string, string][]>(() => Object.entries((value as Row) ?? {}).map(([k, v]) => [k, String(v)]));
  const put = (r: [string, string][]) => { setRows(r); onChange(Object.fromEntries(r.filter(([k, v]) => k.trim() && v !== "").map(([k, v]) => [k.trim(), numeric ? Number(v) : v]))); };
  return <div className="space-y-2">{rows.map(([k, v], i) => <div key={i} className="flex gap-2"><input className="field" aria-label="Name" placeholder="Name" value={k} onChange={(e) => put(rows.map((r, j) => (j === i ? [e.target.value, r[1]] : r)))} /><input className="field max-w-28" aria-label="Value" type={numeric ? "number" : "text"} step="any" value={v} onChange={(e) => put(rows.map((r, j) => (j === i ? [r[0], e.target.value] : r)))} /><Button small kind="quiet" onClick={() => put(rows.filter((_, j) => j !== i))}>Remove</Button></div>)}<Button small onClick={() => setRows([...rows, ["", ""]])}>Add</Button></div>;
}

export function RecordForm({ fields, initial, submit, onSave, onDelete }: { fields: Field[]; initial: Row; submit: string; onSave: (v: Row) => Promise<unknown>; onDelete?: () => Promise<unknown> }) {
  const [v, set] = useState<Row>(initial);
  const [bad, setBad] = useState<{ m: string; f: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [sure, setSure] = useState(false);
  const toast = useToast();
  const isNew = !initial.id;
  const act = async (fn: () => Promise<unknown>) => { setBusy(true); setBad(null); try { await fn(); } catch (e) { const f = e instanceof ApiError ? e.fields : []; const m = e instanceof Error ? e.message : "Something went wrong"; setBad({ m, f: f ?? [] }); if (!(e instanceof ApiError)) toast(m, true); } finally { setBusy(false); } };
  return <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void act(() => onSave(Object.fromEntries(fields.filter((f) => (isNew || !f.onlyNew) && (!f.when || f.when(v)) && (isNew ? v[f.key] != null && v[f.key] !== "" : JSON.stringify(v[f.key]) !== JSON.stringify(initial[f.key]))).map((f) => [f.key, v[f.key]])))); }}>
    {bad && <p role="alert" className="rounded-lg bg-rose px-3 py-2 text-brick">{bad.m}</p>}
    <div className="grid grid-cols-2 gap-x-3 gap-y-4">{fields.filter((f) => (isNew || !f.onlyNew) && (!f.when || f.when(v))).map((f) => <div key={f.key} className={cx(f.half ? "max-sm:col-span-2" : "col-span-2", bad?.f.includes(f.key) && "[&_.field]:border-brick")}>
      {["checks", "refs", "pairs", "map"].includes(f.type ?? "") ? <fieldset><legend className="mb-1 text-sm font-medium">{f.label}</legend><Input f={f} value={v[f.key]} onChange={(x) => set((o) => ({ ...o, [f.key]: x }))} />{f.help && <p className="mt-1 text-[13px] text-soft">{f.help}</p>}</fieldset>
        : <Label label={f.label} help={f.help} required={f.required}><Input f={f} value={v[f.key]} onChange={(x) => set((o) => ({ ...o, [f.key]: x }))} /></Label>}
    </div>)}</div>
    <div className="flex items-center gap-2 pt-1"><Button type="submit" kind="main" disabled={busy}>{busy ? "Saving…" : submit}</Button>
      {onDelete && (sure ? <span className="ml-auto flex items-center gap-2"><span className="text-soft">Delete for good?</span><Button small kind="danger" disabled={busy} onClick={() => act(onDelete)}>Delete</Button><Button small kind="quiet" onClick={() => setSure(false)}>Keep</Button></span> : <Button className="ml-auto" kind="danger" onClick={() => setSure(true)}>Delete</Button>)}</div>
  </form>;
}

const defaults = (fields: Field[]) => Object.fromEntries(fields.filter((f) => f.initial !== undefined).map((f) => [f.key, f.initial]));

/** A searchable list with add, edit and delete, driven by a description of the record. */
export function Records({ r, bare }: { r: Resource; bare?: boolean }) {
  const { can, ws } = useSession();
  const router = useRouter();
  const [q, setQ] = useState("");
  const [typed, setTyped] = useState("");
  const [f, setF] = useState<Row>({});
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<Row | null>(null);
  const size = 50;
  useEffect(() => { const t = setTimeout(() => { setQ(typed); setPage(0); }, 250); return () => clearTimeout(t); }, [typed]);
  const params = { ...r.fixed, ...f, q };
  const list = useApi<{ items: Row[]; total: number }>(`/r/${r.name}${query({ ...params, limit: size, offset: page * size, order: r.order })}`);
  const { run } = useAction();
  const mayWrite = r.fields && (!r.write || can(r.write)), mayAdd = mayWrite && r.add !== false;
  const done = async (m: string) => { setOpen(null); await refreshAll(); void run(async () => {}, m); };
  const filtered = Boolean(q || Object.values(f).some(Boolean));
  const tools = <div className="flex flex-wrap items-center gap-2 px-5 pt-4 pb-2">
    {r.search !== false && <label className="relative min-w-52 flex-1 max-sm:min-w-full sm:max-w-xs"><Search size={16} className="absolute top-3 left-3 text-soft" aria-hidden /><input className="field pl-9" type="search" aria-label={`Search ${r.many.toLowerCase()}`} placeholder={`Search ${r.many.toLowerCase()}`} value={typed} onChange={(e) => setTyped(e.target.value)} /></label>}
    {r.filters?.map((x) => <label key={x.key} className="min-w-36 max-sm:min-w-[calc(50%-4px)] max-sm:flex-1"><span className="sr-only">{x.label}</span><FilterSelect f={x} value={f[x.key]} onChange={(v) => { setF({ ...f, [x.key]: v }); setPage(0); }} /></label>)}
    <span className="ml-auto flex gap-2">{r.exportable && can("export") && <a className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3.5 py-2 font-medium hover:bg-wash" href="#" onClick={(e) => { e.preventDefault(); void run(() => save(`/r/${r.name}/export.csv${query(params)}`, `${r.name}.csv`)); }}><Download size={16} aria-hidden />Export</a>}
      {mayAdd && <Button kind="main" onClick={() => setOpen({})}><Plus size={17} aria-hidden />Add {r.one.toLowerCase()}</Button>}</span>
  </div>;
  const body = list.error ? <Failed error={list.error} retry={list.reload} /> : !list.data ? <Loading /> : !list.data.items.length ? <Empty title={filtered ? "Nothing matches" : `No ${r.many.toLowerCase()} yet`} action={!filtered && mayAdd ? <Button onClick={() => setOpen({})}>Add {r.one.toLowerCase()}</Button> : undefined}>{filtered ? "Try fewer filters or another word." : r.empty}</Empty> : <>
    <Table head={[...r.columns.map((c) => ({ label: c.label, right: c.right })), ...(r.actions ? [""] : [])]}>{list.data.items.map((x) => {
      const go = r.href ? () => router.push(r.href!(x)) : mayWrite && r.edit !== false ? () => setOpen(x) : undefined;
      return <tr key={x.id} className={cx(go && "cursor-pointer hover:bg-wash/60")} onClick={(e) => { if (go && !(e.target as HTMLElement).closest("a,button,select,input")) go(); }}>
        {r.columns.map((c, i) => <td key={c.key} className={cx(c.right && "text-right", i === 0 && "font-medium")}>{i === 0 && go ? <button type="button" className="text-left font-medium hover:underline" onClick={go}>{cell(c, x, ws.currency)}</button> : cell(c, x, ws.currency)}</td>)}
        {r.actions && <td className="text-right whitespace-nowrap">{r.actions(x, list.reload)}</td>}
      </tr>; })}</Table>
    {(list.data.total > size || page > 0) && <div className="flex items-center justify-between border-t border-line px-5 py-3 text-soft"><span>{page * size + 1} to {page * size + list.data.items.length} of {num(list.data.total)}</span><span className="flex gap-2"><Button small disabled={!page} onClick={() => setPage(page - 1)}>Previous</Button><Button small disabled={(page + 1) * size >= list.data.total} onClick={() => setPage(page + 1)}>Next</Button></span></div>}
  </>;
  return <>
    <section className={bare ? "" : "rounded-2xl border border-line bg-card"}>{tools}{body}</section>
    {open && r.fields && <Drawer title={open.id ? `Edit ${r.one.toLowerCase()}` : `Add ${r.one.toLowerCase()}`} onClose={() => setOpen(null)}>
      <RecordForm fields={r.fields} initial={open.id ? open : { ...defaults(r.fields), ...r.fixed }} submit={open.id ? "Save changes" : `Add ${r.one.toLowerCase()}`}
        onSave={async (v) => { if (open.id) await api("PATCH", `/r/${r.name}/${open.id}`, v); else await api("POST", `/r/${r.name}`, { ...r.fixed, ...v }); await done(open.id ? "Changes saved" : `${r.one} added`); }}
        onDelete={open.id && r.remove && can(r.remove) ? async () => { await api("DELETE", `/r/${r.name}/${open.id}`); await done(`${r.one} deleted`); } : undefined} />
    </Drawer>}
  </>;
}
function FilterSelect({ f, value, onChange }: { f: Field; value: unknown; onChange: (v: string) => void }) {
  const rows = useRef_(f.type === "ref" ? f.from : undefined);
  const opts = f.type === "ref" ? rows.map((r) => [r.id, label(r, f.show)] as const) : (f.options ?? []).map((o) => (Array.isArray(o) ? o : ([o, words(o)] as const)));
  return <select className="field" value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)}><option value="">{f.label}: all</option>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>;
}
export async function save(path: string, name: string) {
  const { getWorkspace } = await import("@/lib/api");
  const r = await fetch(`/api/v1${path}`, { headers: { "x-estara": "1", "x-workspace-id": getWorkspace() ?? "" } });
  if (!r.ok) throw new Error((await r.json().catch(() => ({})))?.error ?? "The download failed");
  const u = URL.createObjectURL(await r.blob());
  Object.assign(document.createElement("a"), { href: u, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(u), 5000);
}
