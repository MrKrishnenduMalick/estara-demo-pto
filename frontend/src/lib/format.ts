export const words = (s: unknown) => String(s ?? "").replace(/[_.]/g, " ").replace(/^./, (c) => c.toUpperCase());
export const num = (v: unknown, d = 0) => (v == null || v === "" ? "–" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d }));

export function money(v: unknown, currency = "INR", short = false) {
  if (v == null || v === "") return "–";
  const n = Number(v);
  if (short && currency === "INR" && Math.abs(n) >= 1e5) return n >= 1e7 ? `₹${trim(n / 1e7)} crore` : `₹${trim(n / 1e5)} lakh`;
  return n.toLocaleString(currency === "INR" ? "en-IN" : "en-US", { style: "currency", currency, maximumFractionDigits: Math.abs(n) < 100 && n % 1 ? 2 : 0 });
}
/** Homes in India are described by BHK; elsewhere by bedrooms. */
export const beds = (n: unknown, currency = "INR") => (currency === "INR" ? `${n} BHK` : `${n} bedroom${Number(n) === 1 ? "" : "s"}`);
const trim = (n: number) => n.toFixed(2).replace(/\.?0+$/, "");

let zone: string | undefined;
export const setZone = (z?: string) => { zone = z; };
const fmt = (v: unknown, o: Intl.DateTimeFormatOptions) => (v ? new Date(String(v)).toLocaleString("en-IN", { timeZone: zone, ...o }) : "–");
export const day = (v: unknown) => (typeof v === "string" && v.length === 10 ? new Date(`${v}T00:00:00Z`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : fmt(v, { day: "numeric", month: "short", year: "numeric" }));
export const when = (v: unknown) => fmt(v, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
export function ago(v: unknown) {
  if (!v) return "–";
  const s = (Date.now() - new Date(String(v)).getTime()) / 1000, a = Math.abs(s);
  if (a < 60) return "just now";
  const [n, u] = a < 3600 ? [a / 60, "min"] : a < 86400 ? [a / 3600, "h"] : a < 86400 * 30 ? [a / 86400, "d"] : [0, ""];
  return u ? (s > 0 ? `${Math.floor(n)} ${u} ago` : `in ${Math.floor(n)} ${u}`) : day(v);
}
export const secs = (v: unknown) => (v == null ? "–" : `${Math.floor(Number(v) / 60)}:${String(Math.round(Number(v)) % 60).padStart(2, "0")}`);

/** A date-time box shows the workspace's local time; the API gets the exact moment. */
export function toLocalInput(v: unknown) {
  if (!v) return "";
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(String(v))).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}
export function fromLocalInput(v: string) {
  if (!v) return null;
  const guess = new Date(`${v}Z`).getTime();
  const shown = new Date(`${toLocalInput(new Date(guess).toISOString())}Z`).getTime();
  return new Date(guess - (shown - guess)).toISOString();
}
