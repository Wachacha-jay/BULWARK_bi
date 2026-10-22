import { createContext, useCallback, useContext, useEffect, useState } from "react";

const TOKEN = "bulwark_token";
export const getToken = () => sessionStorage.getItem(TOKEN);
export const setToken = (t: string | null) => (t ? sessionStorage.setItem(TOKEN, t) : sessionStorage.removeItem(TOKEN));

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string, public reasons?: string[]) { super(message); }
}

export async function api<T = any>(path: string, opts: { method?: string; body?: any; form?: FormData; params?: Record<string, any> } = {}): Promise<T> {
  const q = new URLSearchParams();
  Object.entries(opts.params || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") q.set(k, String(v)); });
  const url = `/api${path}${q.toString() ? "?" + q : ""}`;
  const headers: Record<string, string> = {};
  const t = getToken();
  if (t) headers.Authorization = `Bearer ${t}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.body); }
  const res = await fetch(url, { method: opts.method || (body ? "POST" : "GET"), headers, body });
  if (res.status === 401 && t) { setToken(null); window.location.href = "/"; }
  if (!res.ok) {
    let e: any = {};
    try { e = (await res.json()).error || {}; } catch { /* non-JSON error */ }
    throw new ApiError(res.status, e.message || `Request failed (${res.status})`, e.code, e.reasons);
  }
  return res.json();
}

export async function download(path: string, params: Record<string, any>, filename: string) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]);
  const res = await fetch(`/api${path}?${q}`, { headers: { Authorization: `Bearer ${getToken()}` } });
  if (!res.ok) throw new ApiError(res.status, "Download failed");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

export interface Filters { date_from: string; date_to: string; region: string; salesperson: string; product: string }
export const emptyFilters: Filters = { date_from: "", date_to: "", region: "", salesperson: "", product: "" };
export const FilterCtx = createContext<{ filters: Filters; setFilters: (f: Filters) => void }>({ filters: emptyFilters, setFilters: () => {} });
export const useFilters = () => useContext(FilterCtx);

export function useApi<T = any>(path: string, extra: Record<string, any> = {}, useGlobalFilters = true) {
  const { filters } = useFilters();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const key = JSON.stringify([path, extra, useGlobalFilters ? filters : null]);
  const load = useCallback(() => {
    setLoading(true);
    api<T>(path, { params: { ...(useGlobalFilters ? filters : {}), ...extra } })
      .then((d) => { setData(d); setError(null); })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(load, [load]);
  return { data, error, loading, reload: load };
}
