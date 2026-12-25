import { cookies } from "next/headers";
import { API, forwarded, keep, sameSite } from "@/lib/server/backend";

/** Sign-in steps that return tokens. The tokens go into cookies that page scripts cannot read. */
export async function POST(req: Request, { params }: { params: Promise<{ action: string }> }) {
  if (!sameSite(req)) return Response.json({ error: "Request refused" }, { status: 403 });
  const { action } = await params;
  const body = await req.json().catch(() => ({}));
  const at = (await cookies()).get("estara_at")?.value;
  const h: Record<string, string> = { "content-type": "application/json", ...(await forwarded()), ...(at ? { authorization: `Bearer ${at}` } : {}) };
  const call = (path: string, data: unknown) => fetch(`${API}/v1/auth/${path}`, { method: "POST", headers: h, body: JSON.stringify(data), cache: "no-store" });
  try {
    if (action === "logout") { await call("logout", {}).catch(() => null); await keep(null); return Response.json({ ok: true }); }
    if (action === "adopt") { // the link in a password-reset or confirmation email
      if (typeof body.access_token !== "string") return Response.json({ error: "This link is not complete" }, { status: 422 });
      await keep({ access_token: body.access_token, refresh_token: String(body.refresh_token ?? "") });
      return Response.json({ ok: true });
    }
    let r: Response;
    if (action === "login" || action === "signup") r = await call(action, body);
    else if (action === "password") r = await call("password", body);
    else if (action === "mfa" && /^[0-9a-f-]{36}$/.test(body.factor_id)) r = await call(`mfa/factors/${body.factor_id}/verify`, { challenge_id: body.challenge_id, code: body.code });
    else return Response.json({ error: "Not found" }, { status: 404 });
    const d = await r.json().catch(() => ({ error: "Sign-in failed" }));
    if (r.ok && d.access_token) { await keep(d); return Response.json({ ok: true }); }
    return Response.json(d, { status: r.status });
  } catch {
    return Response.json({ error: "The server cannot be reached. Please try again shortly." }, { status: 503 });
  }
}
