import "server-only";
import { cookies, headers } from "next/headers";

export const API = (process.env.API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const HOPS = Number(process.env.TRUSTED_PROXY_HOPS ?? 1);
const secure = process.env.NODE_ENV === "production" && process.env.INSECURE_COOKIES !== "1";
type Session = { access_token: string; refresh_token: string };

/** Headers that tell the API which visitor this is for. Only our secret makes it believe them. */
export async function forwarded(): Promise<Record<string, string>> {
  const chain = ((await headers()).get("x-forwarded-for") ?? "").split(",").map((s) => s.trim()).filter(Boolean);
  const ip = chain.at(-Math.max(1, HOPS)) ?? "local";
  return { "x-proxy-secret": process.env.WEB_PROXY_SECRET ?? "", "x-client-ip": ip };
}

export async function keep(s: Session | null) {
  const jar = await cookies();
  const base = { httpOnly: true, secure, sameSite: "lax" as const, path: "/" };
  if (!s) { jar.delete("estara_at"); jar.delete("estara_rt"); return; }
  jar.set("estara_at", s.access_token, { ...base, maxAge: 60 * 60 * 24 });
  if (s.refresh_token) jar.set("estara_rt", s.refresh_token, { ...base, maxAge: 60 * 60 * 24 * 7 });
}

// Several requests can find the token expired at once; they share one refresh.
const refreshing = new Map<string, Promise<Session | null>>();
export async function refresh(): Promise<string | null> {
  const rt = (await cookies()).get("estara_rt")?.value;
  if (!rt) return null;
  let p = refreshing.get(rt);
  if (!p) {
    p = fetch(`${API}/v1/auth/refresh`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ refresh_token: rt }), cache: "no-store" })
      .then(async (r) => (r.ok ? ((await r.json()) as Session) : null)).catch(() => null);
    refreshing.set(rt, p);
    setTimeout(() => refreshing.delete(rt), 10_000).unref?.();
  }
  const s = await p;
  await keep(s);
  return s?.access_token ?? null;
}

/** Cookies are sent automatically, so writes must also carry a header another website cannot add. */
export const sameSite = (r: Request) => r.headers.get("x-estara") === "1";
