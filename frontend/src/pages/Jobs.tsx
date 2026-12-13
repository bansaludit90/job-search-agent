import React, { useState } from "react";
import { api, fmtDate, label, money } from "../api";
import { Busy, Chip, EligibilityChip, Err, Section, useLoad } from "../ui";

export default function Jobs({ list, onOpenApp }: { list: "today" | "saved" | "all"; onOpenApp: (id: string) => void }) {
  const [f, setF] = useState({ q: "", state: "", remote: "", eligibility: "", min_score: "", industry: "" });
  const qs = new URLSearchParams({ list, ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)) }).toString();
  const [data, reload, err] = useLoad<any>(() => api(`/jobs?${qs}`), [qs]);
  const [open, setOpen] = useState<string | null>(null);
  const [msg, setMsg] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function addToTodo(jobId: string, force = false) {
    setMsg(undefined);
    try {
      const r = await api("/applications", { body: { job_id: jobId, force } });
      setMsg("Added to your to-do list. The agent is preparing the application and a cover-letter draft.");
      reload(); onOpenApp(r.application.id);
    } catch (e: any) {
      const w = e.detail?.warnings;
      if (w?.some((x: any) => x.kind === "same_role")) setMsg("You already track this role.");
      else if (w && confirm(`You already track related roles at this company:\n${w.map((x: any) => `- ${x.title} (${label(x.status)})`).join("\n")}\n\nAdd anyway?`)) addToTodo(jobId, true);
      else setMsg(e.message);
    }
  }
  async function runNow() { setBusy(true); await api("/runs/discovery", { body: {} }); setMsg("Discovery started. Refresh in a few minutes."); setBusy(false); }
  async function patch(id: string, body: any) { await api(`/jobs/${id}`, { method: "PATCH", body }); reload(); }

  const counts = data?.daily_list?.counts;
  const title = { today: "Today's U.S. jobs", saved: "Saved jobs", all: "All jobs" }[list];
  return (
    <Section title={title} right={<>
      {list === "today" && <button onClick={runNow} disabled={busy}>Run discovery now</button>}
      <a className="btn" href={`/api/jobs/export.csv?list=${list}`}>Export CSV</a></>}>
      {list === "today" && counts && <p className="muted">
        {fmtDate(data.daily_list.date)}: {counts.total} jobs ({counts.eligible} state they sponsor or accept OPT, {counts.needs_verification} need verification).
        {!counts.met_target && ` Below the target of ${counts.target}: only listings that passed the checks are shown.`}</p>}
      <div className="filters">
        <input placeholder="Search title, company, city" value={f.q} onChange={e => setF({ ...f, q: e.target.value })} />
        <input placeholder="State (IN)" value={f.state} maxLength={2} onChange={e => setF({ ...f, state: e.target.value.toUpperCase() })} style={{ width: 90 }} />
        <select value={f.remote} onChange={e => setF({ ...f, remote: e.target.value })}>
          <option value="">Any work mode</option><option value="onsite">On-site</option><option value="hybrid">Hybrid</option><option value="remote">Remote</option></select>
        <select value={f.eligibility} onChange={e => setF({ ...f, eligibility: e.target.value })}>
          <option value="">Any eligibility</option><option value="eligible">Eligible</option><option value="needs_verification">Needs verification</option><option value="ineligible">Ineligible</option></select>
        <select value={f.min_score} onChange={e => setF({ ...f, min_score: e.target.value })}>
          <option value="">Any fit</option><option value="50">Fit 50+</option><option value="70">Fit 70+</option></select>
        <select value={f.industry} onChange={e => setF({ ...f, industry: e.target.value })}>
          <option value="">Any industry</option>{["investment_banking", "consulting", "valuation", "audit_tax", "asset_management", "fintech", "financial_data", "tech_bizops"].map(i => <option key={i} value={i}>{label(i)}</option>)}</select>
      </div>
      <Err msg={err} />{msg && <div className="note">{msg}</div>}
      <table>
        <thead><tr><th>Fit</th><th>Company</th><th>Title</th><th>Location</th><th>Eligibility</th><th>Posted</th><th>Pay</th><th>Source</th><th></th></tr></thead>
        <tbody>
          {data?.jobs.map((j: any) => <React.Fragment key={j.id}>
            <tr className="click" onClick={() => setOpen(open === j.id ? null : j.id)}>
              <td><b>{j.fit_score ?? ""}</b></td><td>{j.company}</td><td>{j.title}{j.flags.map((x: any) => <Chip key={x.flag} kind="flag" title={x.reason}>{label(x.flag)}</Chip>)}</td>
              <td>{[j.city, j.state].filter(Boolean).join(", ") || "U.S."} <span className="muted">{label(j.remote_mode)}</span></td>
              <td><EligibilityChip label={j.eligibility} evidence={j.eligibility_evidence} /></td>
              <td>{fmtDate(j.posted_at)}</td><td>{j.comp_max ? `${money(j.comp_min)}–${money(j.comp_max)}` : ""}</td>
              <td>{j.sources.join(", ")}</td>
              <td onClick={e => e.stopPropagation()}>
                {j.application_id ? <button onClick={() => onOpenApp(j.application_id)}>{label(j.application_status)}</button>
                  : <button className="primary" onClick={() => addToTodo(j.id)}>Add to to-do</button>}
              </td>
            </tr>
            {open === j.id && <tr className="detail"><td colSpan={9}><JobDetail id={j.id} patch={patch} /></td></tr>}
          </React.Fragment>)}
        </tbody>
      </table>
      {data && !data.jobs.length && <p className="muted">No jobs yet. Run discovery, or add companies on the Preferences screen.</p>}
    </Section>);
}

function JobDetail({ id, patch }: { id: string; patch: (id: string, b: any) => void }) {
  const [j] = useLoad<any>(() => api(`/jobs/${id}`), [id]);
  if (!j) return <span className="muted">Loading…</span>;
  return <div className="jd">
    <p><b>Why it fits:</b> {j.fit_rationale}</p>
    <p><b>Eligibility evidence:</b> {j.eligibility_evidence ? <q>{j.eligibility_evidence}</q> : "No statement about sponsorship or work authorization in the posting."}
      {" "}<span className="muted">({j.eligibility_method}, checked {fmtDate(j.eligibility_checked_at)}{j.eligibility_source && <>, <a href={j.eligibility_source} target="_blank" rel="noreferrer">source</a></>})</span></p>
    {j.requirements_summary && <><b>Key requirements</b><pre>{j.requirements_summary}</pre></>}
    <p><a href={j.apply_url} target="_blank" rel="noreferrer">Open posting{j.is_direct_link ? " (direct employer link)" : ""}</a> · first seen {fmtDate(j.first_seen_at)} · last verified open {fmtDate(j.last_verified_open_at)}</p>
    <div className="row">
      <button onClick={() => patch(id, { saved: !j.saved })}>{j.saved ? "Unsave" : "Save"}</button>
      <button onClick={() => patch(id, { hidden: true })}>Hide</button>
      <button onClick={() => { const note = prompt("What did you verify? (e.g. recruiter confirmed OPT is fine)"); if (note) patch(id, { eligibility_label: "eligible", eligibility_note: note }); }}>Mark eligible (verified by me)</button>
      <button onClick={() => { const note = prompt("Why is it ineligible?"); if (note) patch(id, { eligibility_label: "ineligible", eligibility_note: note }); }}>Mark ineligible</button>
    </div>
    <details><summary>Full description</summary><pre>{j.description_text}</pre></details>
  </div>;
}
