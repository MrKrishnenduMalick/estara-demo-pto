"use client";
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { MfaNeeded } from "@/components/mfa";
import { api, ApiError, getWorkspace, setWorkspace, type Row } from "./api";
import { setZone } from "./format";

type Session = { me: Row; ws: Row; can: (p: string) => boolean; switchTo: (id: string) => void };
const Ctx = createContext<Session | null>(null);
export const useSession = () => { const s = useContext(Ctx); if (!s) throw new Error("No session"); return s; };

export function SessionProvider({ children, loading, none }: { children: React.ReactNode; loading: React.ReactNode; none: (me: Row, reload: () => void) => React.ReactNode }) {
  const { data: me, mutate } = useSWR<Row>("/auth/me", (p: string) => api("GET", p), { revalidateOnFocus: false });
  const [id, setId] = useState<string | null>(null);
  useEffect(() => {
    if (!me) return;
    const saved = (() => { try { return localStorage.getItem("estara_ws"); } catch { return null; } })();
    const pick = me.workspaces.find((w: Row) => w.workspace_id === saved)?.workspace_id ?? (me.is_platform_admin ? saved : null) ?? me.workspaces[0]?.workspace_id ?? null;
    setWorkspace(pick);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the choice lives in browser storage
    setId(pick);
  }, [me]);
  const { data: ws, error } = useSWR<Row>(id && getWorkspace() === id ? `/workspace#${id}` : null, () => api("GET", "/workspace"), { revalidateOnFocus: false });
  const value = useMemo<Session | null>(() => {
    if (!me || !ws) return null;
    setZone(ws.timezone);
    const perms = new Set<string>(ws.permissions);
    return { me, ws, can: (p) => perms.has(p), switchTo: (w) => { try { localStorage.setItem("estara_ws", w); } catch {} setWorkspace(w); location.href = "/"; } };
  }, [me, ws]);
  if (me && error instanceof ApiError && error.code === "mfa_required") return <MfaNeeded me={me} />;
  if (me && (!id || error) && (!me.workspaces.length || error)) return <>{none(me, () => { void mutate(); })}</>;
  return value ? <Ctx.Provider value={value}>{children}</Ctx.Provider> : <>{loading}</>;
}
