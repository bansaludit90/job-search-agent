import React from "react";
import { api, fmtDate, label, STATUSES } from "../api";
import { Err, Section, useLoad } from "../ui";

export default function Tracker({ onOpenApp }: { onOpenApp: (id: string) => void }) {
  const [apps, reload, err] = useLoad<any[]>(() => api("/applications"));
  async function setStatus(id: string, status: string) { await api(`/applications/${id}`, { method: "PATCH", body: { status } }); reload(); }
  async function setField(id: string, body: any) { await api(`/applications/${id}`, { method: "PATCH", body }); reload(); }
  return <Section title="Applications tracker" right={<a className="btn" href="/api/applications/export.csv">Export CSV</a>}>
    <Err msg={err} />
    <table><thead><tr><th>Company</th><th>Role</th><th>Location</th><th>Status</th><th>Applied</th><th>Follow up</th><th>Recruiter</th><th>Prefill</th><th></th></tr></thead>
      <tbody>{apps?.map(a => <tr key={a.id}>
        <td>{a.job.company}</td><td><a href={a.job.apply_url} target="_blank" rel="noreferrer">{a.job.title}</a></td>
        <td>{[a.job.city, a.job.state].filter(Boolean).join(", ")}</td>
        <td><select value={a.status} onChange={e => setStatus(a.id, e.target.value)}>{STATUSES.map(s => <option key={s} value={s}>{label(s)}</option>)}</select></td>
        <td>{fmtDate(a.applied_at)}</td>
        <td><input type="date" value={a.follow_up_date || ""} onChange={e => setField(a.id, { follow_up_date: e.target.value || null })} /></td>
        <td>{a.recruiter_name || ""}</td>
        <td>{a.prefill ? `${a.prefill.filled} filled, ${a.prefill.needs_answer} to answer` : "preparing…"}</td>
        <td><button onClick={() => onOpenApp(a.id)}>Open</button></td>
      </tr>)}</tbody></table>
    {apps && !apps.length && <p className="muted">Nothing tracked yet. Add jobs from Today's list.</p>}
  </Section>;
}
