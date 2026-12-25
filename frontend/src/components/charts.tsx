"use client";
import { useEffect, useRef, useState } from "react";
import { day, num } from "@/lib/format";

type Series = { label: string; color: string; values: number[] };
/** Daily lines on one shared scale. Point at a day, or use the table, to read exact values. */
export function Lines({ days, series, format = num, height = 200 }: { days: string[]; series: Series[]; format?: (v: number) => string; height?: number }) {
  const [at, setAt] = useState<number | null>(null);
  const box = useRef<HTMLElement>(null);
  const [W, setW] = useState(720); // drawn at its real width, so the text stays readable on a phone
  useEffect(() => { if (!box.current || typeof ResizeObserver === "undefined") return; const o = new ResizeObserver(([e]) => setW(Math.max(260, Math.round(e!.contentRect.width)))); o.observe(box.current); return () => o.disconnect(); }, []);
  const L = 46, B = 24, T = 10, n = days.length;
  const max = nice(Math.max(1, ...series.flatMap((s) => s.values)));
  const x = (i: number) => L + (n < 2 ? 0 : (i * (W - L - 10)) / (n - 1)), y = (v: number) => T + (1 - v / max) * (height - T - B);
  const ticks = [0, max / 2, max];
  const every = Math.max(1, Math.ceil(n / Math.max(3, Math.floor(W / 110))));
  return <figure ref={box}>
    <figcaption className="mb-2 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">{series.map((s) => <span key={s.label} className="inline-flex items-center gap-1.5"><i className="h-0.5 w-4 rounded" style={{ background: s.color }} />{s.label}{at != null && <b>{format(s.values[at] ?? 0)}</b>}</span>)}<span className="ml-auto text-soft">{at != null ? day(days[at]) : ""}</span></figcaption>
    <svg viewBox={`0 0 ${W} ${height}`} className="w-full" role="img" aria-label={series.map((s) => `${s.label}: ${format(s.values.reduce((a, b) => a + b, 0))} in total`).join("; ")} onPointerLeave={() => setAt(null)}
      onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt(Math.min(n - 1, Math.max(0, Math.round((((e.clientX - r.left) / r.width) * W - L) / ((W - L - 10) / Math.max(1, n - 1)))))); }}>
      {ticks.map((t) => <g key={t}><line x1={L} x2={W - 10} y1={y(t)} y2={y(t)} stroke="var(--color-line)" /><text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize="12" fill="var(--color-soft)">{compact(t)}</text></g>)}
      {days.map((d, i) => i % every === 0 && <text key={d} x={x(i)} y={height - 5} textAnchor={i === 0 ? "start" : i > n - 1 - every / 2 ? "end" : "middle"} fontSize="12" fill="var(--color-soft)">{day(d).replace(/ \d{4}$/, "")}</text>)}
      {at != null && <line x1={x(at)} x2={x(at)} y1={T} y2={height - B} stroke="var(--color-soft)" strokeDasharray="3 3" />}
      {series.map((s) => <g key={s.label}><polyline fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ")} />{at != null && <circle cx={x(at)} cy={y(s.values[at] ?? 0)} r="4" fill={s.color} stroke="#fff" strokeWidth="2" />}</g>)}
    </svg>
  </figure>;
}
const nice = (v: number) => { const p = 10 ** Math.floor(Math.log10(v)); return [1, 2, 4, 5, 10].map((m) => m * p).find((m) => m >= v && (m >= 2 || p > 1)) ?? Math.max(2, v); };
const compact = (v: number) => (v >= 1e5 ? `${+(v / 1e5).toFixed(1)}L` : v >= 1000 ? `${+(v / 1000).toFixed(1)}k` : String(+v.toFixed(1)));

/** Ranked bars with the number written beside each. */
export function Bars({ rows, format = num, color = "var(--color-pine)" }: { rows: { label: string; value: number; note?: string }[]; format?: (v: number) => string; color?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return <ul className="space-y-2.5">{rows.map((r) => <li key={r.label} className="grid grid-cols-[minmax(90px,34%)_1fr_auto] items-center gap-3"><span className="truncate" title={r.label}>{r.label}</span><span className="h-2.5 rounded-sm bg-wash"><i className="block h-full rounded-sm" style={{ width: `${(100 * r.value) / max}%`, background: color, minWidth: r.value ? 3 : 0 }} /></span><span className="text-right"><b className="font-semibold">{format(r.value)}</b>{r.note && <span className="ml-1.5 text-soft">{r.note}</span>}</span></li>)}</ul>;
}
export const Stat = ({ label, value, note, href }: { label: string; value: React.ReactNode; note?: React.ReactNode; href?: string }) => {
  const body = <><p className="text-soft">{label}</p><p className="mt-1 text-[26px] leading-none font-semibold tracking-tight">{value}</p>{note && <p className="mt-1.5 text-[13px] text-soft">{note}</p>}</>;
   
  return href ? <a href={href} className="block min-w-0 px-5 py-4 hover:bg-wash">{body}</a> : <div className="min-w-0 px-5 py-4">{body}</div>;
};
export const StatRow = ({ children }: { children: React.ReactNode }) => <div className="grid grid-cols-2 divide-line overflow-hidden rounded-2xl border border-line bg-card md:grid-cols-4 [&>*]:border-line [&>*:nth-child(even)]:border-l md:[&>*+*]:border-l max-md:[&>*:nth-child(n+3)]:border-t md:[&>*:nth-child(n+5)]:border-t md:[&>*:nth-child(5)]:border-l-0">{children}</div>;
