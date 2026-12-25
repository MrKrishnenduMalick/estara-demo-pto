import { cookies } from "next/headers";
import { API, forwarded, refresh, sameSite } from "@/lib/server/backend";

const PASS = ["content-type", "content-disposition", "x-request-id"];

async function handle(req: Request) {
  if (!sameSite(req) && !(req.method === "GET" && new URL(req.url).pathname.includes("/files/"))) return Response.json({ error: "Request refused" }, { status: 403 });
  const url = new URL(req.url);
  const target = `${API}${url.pathname.replace(/^\/api/, "")}${url.search}`;
  const body = req.method === "GET" || req.method === "HEAD" ? undefined : await req.arrayBuffer();
  const h: Record<string, string> = await forwarded();
  for (const k of ["content-type", "x-workspace-id"]) { const v = req.headers.get(k); if (v) h[k] = v; }
  const jar = await cookies();
  // Links to files carry no header, so the workspace also travels in a cookie.
  if (!h["x-workspace-id"] && jar.get("estara_ws")) h["x-workspace-id"] = jar.get("estara_ws")!.value;
  const send = (token?: string | null) => fetch(target, { method: req.method, body, cache: "no-store", redirect: "manual", headers: token ? { ...h, authorization: `Bearer ${token}` } : h });
  try {
    let r = await send(jar.get("estara_at")?.value);
    if (r.status === 401) { const t = await refresh(); if (t) r = await send(t); }
    const out = new Headers({ "cache-control": "no-store" });
    for (const k of PASS) { const v = r.headers.get(k); if (v) out.set(k, v); }
    return new Response(r.status === 204 ? null : r.body, { status: r.status, headers: out });
  } catch {
    return Response.json({ error: "The server cannot be reached. Please try again shortly." }, { status: 503 });
  }
}
export { handle as DELETE, handle as GET, handle as PATCH, handle as POST, handle as PUT };
