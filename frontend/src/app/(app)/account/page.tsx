"use client";
import { Mfa } from "@/components/mfa";
import { Button, Card, Label, Page, useAction } from "@/components/ui";
import { session, useApi, type Row } from "@/lib/api";
import { useSession } from "@/lib/session";

export default function P() {
  const { me } = useSession();
  const cfg = useApi<Row>("/auth/config");
  const { busy, run } = useAction();
  const sup = cfg.data?.provider === "supabase";
  return <Page title="Password and security" lead={me.email}><Card title="Change password" className="max-w-xl"><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); const f = e.currentTarget; void run(async () => { await session("password", Object.fromEntries(new FormData(f))); f.reset(); }, "Password changed. Other devices are signed out."); }}>{!sup && <Label label="Current password" required><input className="field" type="password" name="current" autoComplete="current-password" required /></Label>}<Label label="New password" help="At least 12 characters" required><input className="field" type="password" name="password" autoComplete="new-password" minLength={12} required /></Label><Button type="submit" kind="main" disabled={busy}>Change password</Button></form></Card>{sup && <Mfa />}</Page>;
}
