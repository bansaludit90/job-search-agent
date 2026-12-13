// Thin client for the local API. Every mutating call sends the x-jobagent header,
// which the server requires so other websites cannot post to it.
export async function api<T = any>(path: string, opts: { method?: string; body?: any; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = { "x-jobagent": "1" };
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) { headers["content-type"] = "application/json"; body = JSON.stringify(opts.body); }
  const r = await fetch(`/api${path}`, { method: opts.method || (body ? "POST" : "GET"), headers, body });
  if (!r.ok) {
    let msg = `${r.status}`;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : (j.detail?.message || JSON.stringify(j.detail)); } catch {}
    const e: any = new Error(msg); e.status = r.status;
    try { e.detail = (await r.clone().json()).detail; } catch {}
    throw e;
  }
  const ct = r.headers.get("content-type") || "";
  return (ct.includes("json") ? r.json() : r.text()) as Promise<T>;
}

export const fmtDate = (s?: string | null) => (s ? new Date(s).toLocaleDateString() : "");
export const fmtTime = (s?: string | null) => (s ? new Date(s).toLocaleString() : "");
export const STATUSES = ["interested", "preparing", "ready_for_review", "submitted", "assessment_requested",
  "interviewing", "offer", "rejected", "withdrawn", "closed_no_response"];
export const label = (s?: string | null) => (s || "").replace(/_/g, " ").replace(/\b\w/, c => c.toUpperCase());
export const money = (n?: number | null) => (n == null ? "" : n >= 1000 ? `$${Math.round(n / 1000)}k` : `$${n}`);
