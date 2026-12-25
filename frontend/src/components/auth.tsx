"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, session, useApi, type Row } from "@/lib/api";
import { Button, Label } from "./ui";

/** Only a path on this site: never send someone to another website after sign-in. */
export const safeNext = (n: string | null) => (n && /^\/(?![/\\])/.test(n) ? n : "/");

function useForm(fn: (d: Record<string, string>) => Promise<void>) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); setBusy(true); setError("");
    try { await fn(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>); } catch (x) { setError(x instanceof ApiError ? x.message : "Something went wrong. Please try again."); setBusy(false); }
  };
  return { submit, busy, error: error && <p role="alert" className="rounded-lg bg-rose px-3 py-2 text-brick">{error}</p> };
}

export function Login() {
  const next = safeNext(useSearchParams().get("next"));
  const cfg = useApi("/auth/config");
  const [factor, setFactor] = useState<Row | null>(null);
  const go = () => { location.href = next; };
  const f = useForm(async (d) => {
    await session("login", d);
    if (cfg.data?.provider === "supabase") { const m = await api("GET", "/auth/mfa/factors"); const v = (m.factors as Row[]).find((x) => x.status === "verified"); if (v) { setFactor(v); return; } }
    go();
  });
  const code = useForm(async (d) => { const ch = await api("POST", `/auth/mfa/factors/${factor!.id}/challenge`, {}); await session("mfa", { factor_id: factor!.id, challenge_id: ch.id, code: d.code }); go(); });
  if (factor) return <form className="space-y-4" onSubmit={code.submit}><h1>Enter your sign-in code</h1>{code.error}<Label label="6-digit code" help="From your authenticator app"><input className="field" name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required autoFocus /></Label><Button type="submit" kind="main" className="w-full" disabled={code.busy}>Continue</Button></form>;
  return <form className="space-y-4" onSubmit={f.submit}>
    <h1>Sign in</h1>{f.error}
    <Label label="Email"><input className="field" name="email" type="email" autoComplete="email" required autoFocus /></Label>
    <Label label="Password"><input className="field" name="password" type="password" autoComplete="current-password" required /></Label>
    <Button type="submit" kind="main" className="w-full" disabled={f.busy}>{f.busy ? "Signing in…" : "Sign in"}</Button>
    <p className="flex justify-between"><Link className="link" href="/reset">Forgot password?</Link>{cfg.data?.allow_signup && <Link className="link" href={`/signup?next=${encodeURIComponent(next)}`}>Create an account</Link>}</p>
  </form>;
}

export function Signup() {
  const next = safeNext(useSearchParams().get("next"));
  const [sent, setSent] = useState(false);
  const f = useForm(async (d) => { const r = await session("signup", d); if (r.confirm_email) setSent(true); else location.href = next; });
  if (sent) return <div><h1>Check your email</h1><p className="mt-2 text-soft">Open the link we sent you to finish. Then <Link className="link" href="/login">sign in</Link>.</p></div>;
  return <form className="space-y-4" onSubmit={f.submit}>
    <h1>Create your account</h1>{f.error}
    <Label label="Full name"><input className="field" name="full_name" autoComplete="name" required autoFocus /></Label>
    <Label label="Email"><input className="field" name="email" type="email" autoComplete="email" required /></Label>
    <Label label="Password" help="At least 12 characters"><input className="field" name="password" type="password" autoComplete="new-password" minLength={12} required /></Label>
    <Button type="submit" kind="main" className="w-full" disabled={f.busy}>{f.busy ? "Creating…" : "Create account"}</Button>
    <p>Already have one? <Link className="link" href="/login">Sign in</Link></p>
  </form>;
}

export function Reset() {
  const router = useRouter();
  const [stage, setStage] = useState<"ask" | "sent" | "new">("ask");
  useEffect(() => {
    const h = new URLSearchParams(location.hash.slice(1));
    if (h.get("access_token")) { history.replaceState(null, "", "/reset"); void session("adopt", { access_token: h.get("access_token"), refresh_token: h.get("refresh_token") }).then(() => setStage("new")); }
  }, []);
  const ask = useForm(async (d) => { await api("POST", "/auth/recover", d); setStage("sent"); });
  const set = useForm(async (d) => { await session("password", d); router.push("/"); });
  if (stage === "sent") return <div><h1>Check your email</h1><p className="mt-2 text-soft">If that address has an account, a reset link is on its way.</p></div>;
  if (stage === "new") return <form className="space-y-4" onSubmit={set.submit}><h1>Choose a new password</h1>{set.error}<Label label="New password" help="At least 12 characters"><input className="field" name="password" type="password" autoComplete="new-password" minLength={12} required autoFocus /></Label><Button type="submit" kind="main" className="w-full" disabled={set.busy}>Save password</Button></form>;
  return <form className="space-y-4" onSubmit={ask.submit}><h1>Reset your password</h1>{ask.error}<Label label="Email"><input className="field" name="email" type="email" autoComplete="email" required autoFocus /></Label><Button type="submit" kind="main" className="w-full" disabled={ask.busy}>Send reset link</Button><p><Link className="link" href="/login">Back to sign in</Link></p></form>;
}

export function Invite() {
  const token = useSearchParams().get("token") ?? "";
  const me = useApi("/auth/me", { shouldRetryOnError: false });
  const [error, setError] = useState("");
  const here = `/invite?token=${encodeURIComponent(token)}`;
  const accept = async () => { try { const r = await api("POST", "/invitations/accept", { token }); try { localStorage.setItem("estara_ws", r.workspace_id); } catch {} location.href = "/"; } catch (e) { setError((e as Error).message); } };
  return <div className="space-y-4"><h1>Join the workspace</h1>{error && <p role="alert" className="rounded-lg bg-rose px-3 py-2 text-brick">{error}</p>}
    {me.data ? <><p className="text-soft">You are signed in as {me.data.email}.</p><Button kind="main" className="w-full" onClick={accept}>Accept invitation</Button></>
      : <><p className="text-soft">Sign in or create an account with the email that was invited.</p><Link className="block rounded-lg bg-pine px-3.5 py-2 text-center font-medium text-white" href={`/login?next=${encodeURIComponent(here)}`}>Sign in</Link><Link className="link block text-center" href={`/signup?next=${encodeURIComponent(here)}`}>Create an account</Link></>}
  </div>;
}
