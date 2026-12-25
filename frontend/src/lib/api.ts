"use client";
import useSWR, { mutate, type SWRConfiguration } from "swr";

// Records come from many tables; their shape is set by the API.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Row = Record<string, any>;
export class ApiError extends Error {
  constructor(message: string, public status: number, public fields: string[] = [], public code = "") { super(message); }
}
let workspace: string | null = null;
export const setWorkspace = (id: string | null) => {
  workspace = id;
  if (typeof document !== "undefined") document.cookie = `estara_ws=${id ?? ""}; path=/; max-age=${id ? 31536000 : 0}; samesite=lax`;
};
export const getWorkspace = () => workspace;

async function read(r: Response) {
  const d = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new ApiError((d as Row)?.error ?? "Something went wrong. Please try again.", r.status, (d as Row)?.fields, (d as Row)?.code);
  return d;
}
export async function api<T = Row>(method: string, path: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  const r = await fetch(`/api/v1${path}`, { method, body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    headers: { "x-estara": "1", ...(workspace ? { "x-workspace-id": workspace } : {}), ...(body !== undefined && !form ? { "content-type": "application/json" } : {}) } });
  if (r.status === 401 && !/^\/(login|signup|reset|invite)/.test(location.pathname)) location.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`;
  return read(r) as Promise<T>;
}
export async function session(action: string, body: unknown = {}): Promise<Row> {
  return read(await fetch(`/api/session/${action}`, { method: "POST", headers: { "x-estara": "1", "content-type": "application/json" }, body: JSON.stringify(body) }));
}
export function useApi<T = Row>(path: string | null, opts?: SWRConfiguration) {
  const { data, error, isLoading, mutate: again } = useSWR<T, ApiError>(path, (p: string) => api<T>("GET", p), { revalidateOnFocus: false, keepPreviousData: true, ...opts });
  return { data, error, loading: isLoading, reload: () => again() };
}
/** Refetches every open view whose address starts with one of these. */
export const refreshAll = (...prefixes: string[]) => mutate((k) => typeof k === "string" && (!prefixes.length || prefixes.some((p) => k.startsWith(p))));
export const query = (o: Record<string, string | number | null | undefined>) => {
  const q = new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null).map(([k, v]) => [k, String(v)]));
  return q.size ? `?${q}` : "";
};
