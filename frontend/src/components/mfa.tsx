"use client";
import { useState } from "react";
import { api, session, useApi, type Row } from "@/lib/api";
import { Badge, Button, Card, Label, Load, useAction } from "./ui";

/** Shown instead of the workspace when it asks administrators for two-step sign-in and this session has none. */
export function MfaNeeded({ me }: { me: Row }) {
  const q = useApi<Row>("/auth/mfa/factors");
  const out = async () => { await session("logout"); location.href = "/login"; };
  const has = q.data?.factors.some((f: Row) => f.status === "verified");
  return <main className="grid min-h-dvh place-items-center px-4"><div className="w-full max-w-xl space-y-4"><h1>Two-step sign-in is needed</h1><p className="text-soft">Signed in as {me.email}. Administrators of this workspace sign in with a password and a code.</p>
    {has ? <Button kind="main" onClick={out}>Sign in again with your code</Button> : <><Mfa onDone={() => location.reload()} /><Button kind="quiet" onClick={out}>Sign out</Button></>}</div></main>;
}
export function Mfa({ onDone }: { onDone?: () => void }) {
  const q = useApi<Row>("/auth/mfa/factors");
  const [n, setN] = useState<Row | null>(null);
  const { busy, run } = useAction();
  return <Card title="Two-step sign-in" className="max-w-xl"><Load q={q}>{(d) => { const on = d.factors.filter((f: Row) => f.status === "verified"); return on.length ? <div className="space-y-3"><p><Badge>active</Badge> A code from your authenticator app is needed to sign in.</p>{on.map((f: Row) => <Button key={f.id} kind="danger" disabled={busy} onClick={() => run(async () => { await api("DELETE", `/auth/mfa/factors/${f.id}`); await q.reload(); }, "Turned off")}>Turn off</Button>)}</div> : n ? <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); const code = String(new FormData(e.currentTarget).get("code")); void run(async () => { const c = await api("POST", `/auth/mfa/factors/${n.id}/challenge`, {}); await session("mfa", { factor_id: n.id, challenge_id: c.id, code }); setN(null); await q.reload(); onDone?.(); }, "Two-step sign-in is on"); }}><p>Scan this with an authenticator app, then type the code it shows.</p>{ }<img alt="QR code for your authenticator app" className="size-44" src={n.totp.qr_code.startsWith("data:") ? n.totp.qr_code : `data:image/svg+xml;utf8,${encodeURIComponent(n.totp.qr_code)}`} /><p className="text-soft">Or type this key: <code className="break-all">{n.totp.secret}</code></p><Label label="6-digit code"><input className="field" name="code" inputMode="numeric" pattern="[0-9]{6}" required autoComplete="one-time-code" /></Label><Button type="submit" kind="main" disabled={busy}>Turn on</Button></form> : <div><p className="mb-3 text-soft">Asks for a code from your phone as well as your password. Recommended for administrators.</p><Button disabled={busy} onClick={() => run(async () => setN(await api("POST", "/auth/mfa/factors", { factor_type: "totp", friendly_name: `ESTARA ${new Date().toISOString().slice(0, 16)}` })))}>Set up</Button></div>; }}</Load></Card>;
}
