import React, { useState } from "react";
import { api, fmtDate, fmtTime, label } from "../api";
import { Busy, Chip, Err, Section, useLoad } from "../ui";

export function Letters({ onOpenApp }: { onOpenApp: (id: string) => void }) {
  const [apps] = useLoad<any[]>(() => api("/applications"));
  const [docs, reloadDocs] = useLoad<any[]>(() => api("/documents"));
  return <>
    <Section title="Cover-letter drafts">
      <p className="muted">Open an application to draft, edit, and approve its letter.</p>
      <table><thead><tr><th>Company</th><th>Role</th><th>Status</th><th></th></tr></thead>
        <tbody>{apps?.map(a => <tr key={a.id}><td>{a.job.company}</td><td>{a.job.title}</td><td>{label(a.status)}</td>
          <td><button onClick={() => onOpenApp(a.id)}>Open</button></td></tr>)}</tbody></table>
    </Section>
    <Section title="Cover-letter templates">
      <Upload kind="cover_template" onDone={reloadDocs} />
      <ul>{docs?.filter(d => d.kind === "cover_template").map(d => <li key={d.id}>{d.filename} (v{d.version})</li>)}</ul>
    </Section>
  </>;
}

export function Emails() {
  const [review, setReview] = useState(true);
  const [items, reload, err] = useLoad<any[]>(() => api(`/emails?review=${review}`), [review]);
  const [apps] = useLoad<any[]>(() => api("/applications"));
  async function resolve(id: string, body: any) { await api(`/emails/${id}/resolve`, { body }); reload(); }
  return <Section title="Email and status updates" right={<>
    <label><input type="checkbox" checked={review} onChange={e => setReview(e.target.checked)} /> Only needs review</label>
    <button onClick={async () => { try { await api("/runs/email-scan", { body: {} }); alert("Scan started"); } catch (e: any) { alert(e.message); } }}>Scan now</button></>}>
    <Err msg={err} />
    <p className="muted">Scanned daily at 12:00 AM Indianapolis time. Only a two-line summary and a link to the original message are stored.</p>
    <table><thead><tr><th>Received</th><th>From</th><th>Type</th><th>Summary and evidence</th><th>Application</th><th></th></tr></thead>
      <tbody>{items?.map(e => <EmailRow key={e.id} e={e} apps={apps || []} resolve={resolve} />)}</tbody></table>
    {items && !items.length && <p className="muted">Nothing to review.</p>}
  </Section>;
}

function EmailRow({ e, apps, resolve }: any) {
  const [appId, setAppId] = useState(e.matched_application_id || "");
  const [status, setStatus] = useState(e.proposed_status || "");
  return <tr>
    <td>{fmtTime(e.received_at)}</td><td>{e.sender_name}<div className="muted">{e.sender_domain}</div></td>
    <td>{label(e.classification)} <span className="muted">{Math.round(e.confidence * 100)}%</span></td>
    <td>{e.summary}{e.evidence_sentence && <div className="muted"><q>{e.evidence_sentence}</q></div>}
      {e.open_link && <div><a href={e.open_link} target="_blank" rel="noreferrer">Open in Gmail</a></div>}</td>
    <td>{e.review_state === "needs_review" ? <select value={appId} onChange={x => setAppId(x.target.value)}>
      <option value="">Choose application</option>{apps.map((a: any) => <option key={a.id} value={a.id}>{a.job.company}: {a.job.title}</option>)}</select>
      : e.application ? `${e.application.company}: ${e.application.title}` : ""}</td>
    <td>{e.review_state === "needs_review" ? <div className="row">
      <select value={status} onChange={x => setStatus(x.target.value)}><option value="">Status</option>
        {["submitted", "assessment_requested", "interviewing", "offer", "rejected"].map(s => <option key={s} value={s}>{label(s)}</option>)}</select>
      <button disabled={!appId || !status} onClick={() => resolve(e.id, { action: "apply", application_id: appId, status })}>Apply</button>
      <button onClick={() => resolve(e.id, { action: "dismiss" })}>Dismiss</button></div> : label(e.review_state)}</td>
  </tr>;
}

export function Upload({ kind, onDone }: { kind: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false); const [msg, setMsg] = useState<string>();
  return <span className="row">
    <input type="file" onChange={async e => {
      const file = e.target.files?.[0]; if (!file) return;
      const fd = new FormData(); fd.append("kind", kind); fd.append("file", file);
      setBusy(true); setMsg(undefined);
      try { const r = await api("/documents", { form: fd }); setMsg(r.facts_proposed ? `${r.facts_proposed} facts extracted for you to confirm.` : r.llm_available ? "Uploaded." : "Uploaded. Connect Claude to extract facts automatically."); onDone(); }
      catch (x: any) { setMsg(x.message); }
      setBusy(false); e.target.value = "";
    }} /><Busy on={busy} />{msg && <span className="muted">{msg}</span>}</span>;
}

export function Profile() {
  const [docs, reloadDocs] = useLoad<any[]>(() => api("/documents"));
  const [facts, reloadFacts] = useLoad<any[]>(() => api("/facts"));
  const [answers, reloadAnswers] = useLoad<any[]>(() => api("/answers"));
  const [wa, reloadWa] = useLoad<any>(() => api("/work-authorization"));
  const [hist] = useLoad<any[]>(() => api("/facts/history"), [facts]);
  const [nf, setNf] = useState({ key: "", value: "" });
  const [na, setNa] = useState({ question_text: "", answer: "", scope: "default", scope_value: "" });
  const reloadAll = () => { reloadDocs(); reloadFacts(); };
  async function factAction(id: string, body: any) { await api(`/facts/${id}`, { method: "PATCH", body }); reloadFacts(); }
  const review = facts?.filter(f => f.status !== "confirmed") || [];
  const confirmed = facts?.filter(f => f.status === "confirmed") || [];

  return <>
    <Section title="Documents">
      <div className="row">{["resume", "transcript", "linkedin_export", "auth_doc", "other"].map(k => <div key={k}><b>{label(k)}</b><br /><Upload kind={k} onDone={reloadAll} /></div>)}</div>
      <p className="muted">LinkedIn: use Settings → Data privacy → Get a copy of your data, then upload the .zip. Only documents marked “approved for upload” can ever be attached to an application.</p>
      <table><thead><tr><th>Kind</th><th>File</th><th>Version</th><th>Uploaded</th><th>Approved for upload</th><th></th></tr></thead>
        <tbody>{docs?.map(d => <tr key={d.id}><td>{label(d.kind)}</td><td>{d.filename}</td><td>{d.version}</td><td>{fmtDate(d.created_at)}</td>
          <td><input type="checkbox" checked={d.is_approved_for_upload} onChange={async e => { await api(`/documents/${d.id}`, { method: "PATCH", body: { is_approved_for_upload: e.target.checked } }); reloadDocs(); }} /></td>
          <td><a href={`/api/documents/${d.id}/download`}>Download</a> <button onClick={async () => { try { const r = await api(`/documents/${d.id}/extract`, { body: {} }); alert(`${r.facts_proposed} facts proposed`); reloadFacts(); } catch (e: any) { alert(e.message); } }}>Re-extract</button></td></tr>)}</tbody></table>
    </Section>

    <Section title={`Facts to confirm (${review.length})`}>
      <p className="muted">Extracted facts are never used until you confirm them. Conflicts show side by side; confirming one rejects the others.</p>
      <table><thead><tr><th>Field</th><th>Value</th><th>Status</th><th>From</th><th></th></tr></thead>
        <tbody>{review.map(f => <FactRow key={f.id} f={f} act={factAction} />)}</tbody></table>
    </Section>

    <Section title={`Confirmed profile (${confirmed.length})`}>
      <table><tbody>{confirmed.map(f => <FactRow key={f.id} f={f} act={factAction} />)}</tbody></table>
      <div className="row"><input placeholder="field, e.g. skills.technical" value={nf.key} onChange={e => setNf({ ...nf, key: e.target.value })} />
        <input placeholder="value" value={nf.value} onChange={e => setNf({ ...nf, value: e.target.value })} style={{ flex: 1 }} />
        <button disabled={!nf.key || !nf.value} onClick={async () => { await api("/facts", { body: nf }); setNf({ key: "", value: "" }); reloadFacts(); }}>Add fact</button></div>
    </Section>

    <Section title="Work authorization">
      <WorkAuth wa={wa} onSaved={reloadWa} />
    </Section>

    <Section title="Answer library">
      <p className="muted">Approved answers are reused in prefill. The most specific one wins: company, then role type, then default.</p>
      <table><thead><tr><th>Category</th><th>Question</th><th>Answer</th><th>Scope</th><th></th></tr></thead>
        <tbody>{answers?.map(a => <tr key={a.id}><td>{label(a.question_category)}</td><td>{a.question_text}</td><td>{a.answer}</td>
          <td>{label(a.scope)}{a.scope_value ? `: ${a.scope_value}` : ""}</td>
          <td><button onClick={async () => { await api(`/answers/${a.id}`, { method: "DELETE" }); reloadAnswers(); }}>Delete</button></td></tr>)}</tbody></table>
      <div className="row"><input placeholder="Question" value={na.question_text} onChange={e => setNa({ ...na, question_text: e.target.value })} style={{ flex: 1 }} />
        <input placeholder="Answer" value={na.answer} onChange={e => setNa({ ...na, answer: e.target.value })} />
        <select value={na.scope} onChange={e => setNa({ ...na, scope: e.target.value })}><option value="default">Default</option><option value="role_type">Role type</option><option value="company">Company</option></select>
        {na.scope !== "default" && <input placeholder={na.scope === "company" ? "Company name" : "e.g. consulting"} value={na.scope_value} onChange={e => setNa({ ...na, scope_value: e.target.value })} />}
        <button disabled={!na.question_text || !na.answer} onClick={async () => { await api("/answers", { body: { ...na, scope_value: na.scope_value || null } }); setNa({ question_text: "", answer: "", scope: "default", scope_value: "" }); reloadAnswers(); }}>Save answer</button></div>
    </Section>

    <Section title="Change history">
      <table><thead><tr><th>When</th><th>Field</th><th>Change</th><th>By</th></tr></thead>
        <tbody>{hist?.slice(0, 100).map(h => <tr key={h.id}><td>{fmtTime(h.created_at)}</td><td>{h.key}</td>
          <td>{h.old_value !== h.new_value ? `${h.old_value ?? "—"} → ${h.new_value}` : ""} {h.old_status !== h.new_status && <span className="muted">({label(h.old_status) || "new"} → {label(h.new_status)})</span>}</td>
          <td>{h.changed_by}{h.source ? ` · ${h.source}` : ""}</td></tr>)}</tbody></table>
    </Section>
  </>;
}

function FactRow({ f, act }: { f: any; act: (id: string, b: any) => void }) {
  const [v, setV] = useState(f.value);
  return <tr><td>{f.key}</td><td><input value={v} onChange={e => setV(e.target.value)} style={{ width: "100%" }} />
    {f.source_excerpt && <div className="muted">from: “{f.source_excerpt.slice(0, 160)}”</div>}</td>
    <td><Chip kind={f.status === "confirmed" ? "eligible" : f.status === "conflicting" ? "ineligible" : "needs_verification"}>{label(f.status)}</Chip></td>
    <td className="muted">{f.source}</td>
    <td><div className="row">
      {(f.status !== "confirmed" || v !== f.value) && <button className="primary" onClick={() => act(f.id, { value: v, status: "confirmed" })}>Confirm</button>}
      <button onClick={() => act(f.id, { status: "rejected" })}>Reject</button></div></td></tr>;
}

function WorkAuth({ wa, onSaved }: { wa: any; onSaved: () => void }) {
  const [x, setX] = useState<any>(null);
  React.useEffect(() => { setX(wa || { auth_type: "STEM_OPT", needs_sponsorship_now: false, needs_sponsorship_later: true, start_date: "", end_date: "", notes: "" }); }, [wa]);
  if (!x) return null;
  return <div className="row">
    <select value={x.auth_type} onChange={e => setX({ ...x, auth_type: e.target.value })}>{["CPT", "OPT", "STEM_OPT", "H1B", "citizen_or_pr", "other"].map(t => <option key={t} value={t}>{t.replace("_", " ")}</option>)}</select>
    <label><input type="checkbox" checked={x.needs_sponsorship_now} onChange={e => setX({ ...x, needs_sponsorship_now: e.target.checked })} /> Needs sponsorship now</label>
    <label><input type="checkbox" checked={x.needs_sponsorship_later} onChange={e => setX({ ...x, needs_sponsorship_later: e.target.checked })} /> Will need H-1B later</label>
    <label>From <input type="date" value={x.start_date || ""} onChange={e => setX({ ...x, start_date: e.target.value })} /></label>
    <label>To <input type="date" value={x.end_date || ""} onChange={e => setX({ ...x, end_date: e.target.value })} /></label>
    <button onClick={async () => { await api("/work-authorization", { method: "PUT", body: { ...x, start_date: x.start_date || null, end_date: x.end_date || null } }); onSaved(); }}>Save</button>
  </div>;
}

export function Preferences() {
  const [p, reload] = useLoad<any>(() => api("/preferences"));
  const [runs, reloadRuns] = useLoad<any>(() => api("/runs"));
  const [cos, reloadCos] = useLoad<any[]>(() => api("/companies"));
  const [x, setX] = useState<any>(null);
  const [nc, setNc] = useState({ name: "", url: "" });
  const [err, setErr] = useState<string>();
  React.useEffect(() => { if (p) setX({ ...p, states: p.states.join(", "), role_keywords: p.role_keywords.join(", ") }); }, [p]);
  if (!x) return null;
  const split = (s: string) => s.split(",").map(t => t.trim()).filter(Boolean);
  async function save() {
    await api("/preferences", { method: "PUT", body: { ...x, states: split(x.states).map(s => s.toUpperCase()), role_keywords: split(x.role_keywords), min_salary: x.min_salary ? Number(x.min_salary) : null, discovery_hour: Number(x.discovery_hour) } });
    reload(); reloadRuns();
  }
  return <>
    <Section title="Job preferences" right={<button className="primary" onClick={save}>Save</button>}>
      <div className="grid">
        <label>States (comma separated, blank = all U.S.)<input value={x.states} onChange={e => setX({ ...x, states: e.target.value })} /></label>
        <label>Minimum salary (USD/year)<input type="number" value={x.min_salary || ""} onChange={e => setX({ ...x, min_salary: e.target.value })} /></label>
        <label>Graduation date<input type="date" value={x.graduation_date || ""} onChange={e => setX({ ...x, graduation_date: e.target.value || null })} /></label>
        <div>Work modes {["onsite", "hybrid", "remote"].map(m => <label key={m}><input type="checkbox" checked={x.remote_modes.includes(m)} onChange={e => setX({ ...x, remote_modes: e.target.checked ? [...x.remote_modes, m] : x.remote_modes.filter((y: string) => y !== m) })} /> {label(m)}</label>)}</div>
        <label><input type="checkbox" checked={x.include_ineligible} onChange={e => setX({ ...x, include_ineligible: e.target.checked })} /> Include roles that say they don't sponsor</label>
        <label>Cover-letter tone<select value={x.cover_letter_tone} onChange={e => setX({ ...x, cover_letter_tone: e.target.value })}>{["professional", "warm", "direct", "formal"].map(t => <option key={t}>{t}</option>)}</select></label>
        <label>Cover-letter length<select value={x.cover_letter_length} onChange={e => setX({ ...x, cover_letter_length: e.target.value })}><option value="short">Short</option><option value="medium">Medium</option></select></label>
        <label>Style notes for drafts<textarea rows={3} value={x.cover_letter_style_notes || ""} onChange={e => setX({ ...x, cover_letter_style_notes: e.target.value })} /></label>
        <label>Daily discovery time (hour, 0–23, Indianapolis)<input type="number" min={0} max={23} value={x.discovery_hour} onChange={e => setX({ ...x, discovery_hour: e.target.value })} /></label>
        <label><input type="checkbox" checked={x.notifications_enabled} onChange={e => setX({ ...x, notifications_enabled: e.target.checked })} /> Desktop notifications</label>
      </div>
    </Section>
    <Section title="Automations">
      <p>Next runs: {Object.entries(runs?.next_runs || {}).map(([k, v]) => <span key={k} className="chip chip-neutral">{label(k)}: {fmtTime(v as string)}</span>)}</p>
      <table><thead><tr><th>Task</th><th>Started</th><th>Status</th><th>Attempt</th><th>Summary</th></tr></thead>
        <tbody>{runs?.runs.slice(0, 30).map((r: any) => <tr key={r.id}><td>{label(r.task)}</td><td>{fmtTime(r.started_at)}</td>
          <td><Chip kind={r.status === "ok" ? "eligible" : r.status === "failed" ? "ineligible" : "needs_verification"}>{r.status}</Chip></td><td>{r.attempt}</td>
          <td className="muted">{r.error_summary || JSON.stringify(r.summary)}</td></tr>)}</tbody></table>
    </Section>
    <Section title={`Employers searched (${cos?.filter(c => c.ats_status === "ok").length || 0} with a public board)`}>
      <Err msg={err} />
      <div className="row"><input placeholder="Company name" value={nc.name} onChange={e => setNc({ ...nc, name: e.target.value })} />
        <input placeholder="Careers link (Greenhouse, Lever or Ashby), optional" value={nc.url} onChange={e => setNc({ ...nc, url: e.target.value })} style={{ flex: 1 }} />
        <button disabled={!nc.name} onClick={async () => { setErr(undefined); try { await api("/companies", { body: { name: nc.name, url: nc.url || null } }); setNc({ name: "", url: "" }); reloadCos(); } catch (e: any) { setErr(e.message); } }}>Add</button></div>
      <table><thead><tr><th>Company</th><th>Industry</th><th>Board</th><th>Status</th><th></th></tr></thead>
        <tbody>{cos?.map(c => <tr key={c.id}><td>{c.name}</td><td>{label(c.industry)}</td><td>{c.ats_type ? `${c.ats_type}/${c.ats_board_token}` : ""}</td>
          <td>{label(c.ats_status)}</td><td>{c.ats_status !== "disabled" && <button onClick={async () => { await api(`/companies/${c.id}`, { method: "DELETE" }); reloadCos(); }}>Stop searching</button>}</td></tr>)}</tbody></table>
    </Section>
  </>;
}

export function Connections() {
  const [st, reloadSt] = useLoad<any>(() => api("/status"));
  const [conns, reload] = useLoad<any[]>(() => api("/connections"));
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState<string>();
  const [busy, setBusy] = useState(false);
  const r = () => { reload(); reloadSt(); };
  return <>
    <Section title="Connected accounts">
      <p className="muted">Every connection is listed with what it can access. Disconnect revokes access at the provider and deletes the stored token from your Mac's Keychain.</p>
      {msg && <div className="note">{msg}</div>}
      <table><thead><tr><th>Service</th><th>Account</th><th>Access</th><th>Data the agent may use</th><th>Connected</th><th>Expires</th><th></th></tr></thead>
        <tbody>{conns?.map(c => <tr key={c.id} className={c.revoked_at ? "muted" : ""}><td>{label(c.provider)}</td><td>{c.account_label}</td><td>{c.scopes_granted.map((s: string) => s.split("/").pop()).join(", ")}</td>
          <td>{Object.entries(c.data_sources_enabled || {}).map(([k, v]) => <label key={k} style={{ display: "block" }}><input type="checkbox" disabled={!!c.revoked_at} checked={!!v}
            onChange={async e => { await api(`/connections/${c.id}`, { method: "PATCH", body: { data_sources_enabled: { ...c.data_sources_enabled, [k]: e.target.checked } } }); r(); }} /> {label(k)}</label>)}</td>
          <td>{fmtDate(c.connected_at)}</td><td>{c.revoked_at ? `Disconnected ${fmtDate(c.revoked_at)}` : fmtDate(c.expires_at)}</td>
          <td>{!c.revoked_at && <button onClick={async () => { if (confirm(`Disconnect ${c.provider}?`)) { await api(`/connections/${c.id}`, { method: "DELETE" }); r(); } }}>Disconnect</button>}</td></tr>)}</tbody></table>
    </Section>
    <Section title="Gmail (read-only)">
      <ol>
        <li>Create a Google Cloud OAuth client (type: Desktop app) and download its JSON file. The README has the exact steps.</li>
        <li>Upload it here: <input type="file" accept=".json" onChange={async e => { const f = e.target.files?.[0]; if (!f) return; const fd = new FormData(); fd.append("file", f); try { await api("/connections/gmail/client", { form: fd }); setMsg("Google client saved to your Keychain."); r(); } catch (x: any) { setMsg(x.message); } }} />
          {st?.gmail_client_uploaded && <Chip kind="eligible">Saved</Chip>}</li>
        <li><button className="primary" disabled={!st?.gmail_client_uploaded || busy} onClick={async () => { setBusy(true); setMsg("Finish signing in on the Google page that just opened…"); try { await api("/connections/gmail/connect", { body: {} }); setMsg("Gmail connected (read-only)."); } catch (x: any) { setMsg(x.message); } setBusy(false); r(); }}>Connect Gmail</button>
          <span className="muted"> Asks only for permission to read mail. While your Google app is in testing mode, Google ends the sign-in after 7 days; reconnect here when the expiry date passes.</span></li>
      </ol>
    </Section>
    <Section title="Claude (AI model)">
      <p>Status: {st?.llm === "claude" ? <Chip kind="eligible">Connected · {st.llm_model}</Chip> : <Chip kind="needs_verification">Not connected</Chip>}</p>
      <p className="muted">Used for fact extraction, eligibility reading, email classification and cover letters. It receives only the text each task needs, never your SSN, passport or EEO answers.</p>
      <div className="row"><input type="password" placeholder="Anthropic API key" value={key} onChange={e => setKey(e.target.value)} style={{ flex: 1 }} />
        <button disabled={!key} onClick={async () => { await api("/connections/anthropic", { body: { value: key } }); setKey(""); r(); }}>Save to Keychain</button></div>
    </Section>
    <DataControls />
  </>;
}

function DataControls() {
  const [st] = useLoad<any>(() => api("/status"));
  const [pending, setPending] = useState<any>(null);
  return <Section title="Your data">
    <p>Storage: <b>{st?.db_mode === "sqlcipher" ? "Encrypted database (SQLCipher) plus field encryption" : "Field-level encryption for sensitive data"}</b>. Keys are in your Mac's Keychain.</p>
    <div className="row">
      <a className="btn" href="/api/data/export">Export everything (.zip)</a>
      {!pending ? <button className="danger" onClick={async () => setPending(await api("/data/delete-all/request", { body: {} }))}>Delete all data…</button>
        : <><span className="warn">This permanently deletes every record, document and connection.</span>
          <button className="danger" onClick={async () => { await api(`/approvals/${pending.id}`, { body: { approve: true } }); await api(`/data/delete-all/${pending.id}`, { body: {} }); location.reload(); }}>Yes, delete everything</button>
          <button onClick={async () => { await api(`/approvals/${pending.id}`, { body: { approve: false } }); setPending(null); }}>Cancel</button></>}
    </div>
  </Section>;
}

export function Activity() {
  const [rows] = useLoad<any[]>(() => api("/audit?limit=500"));
  const [v] = useLoad<any>(() => api("/audit/verify"));
  return <Section title="Activity and audit log" right={v && <Chip kind={v.intact ? "eligible" : "ineligible"}>{v.intact ? "Log intact" : `Tampering detected at #${v.first_bad_seq}`}</Chip>}>
    <table><thead><tr><th>#</th><th>When</th><th>Who</th><th>Action</th><th>Target</th><th>Details</th><th>Result</th></tr></thead>
      <tbody>{rows?.map(r => <tr key={r.seq}><td>{r.seq}</td><td>{fmtTime(r.at)}</td><td>{r.actor}</td><td>{r.action}</td><td>{r.target_type}</td>
        <td className="muted">{JSON.stringify(r.details)}</td><td>{r.outcome}</td></tr>)}</tbody></table>
  </Section>;
}
