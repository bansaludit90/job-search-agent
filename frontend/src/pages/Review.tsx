import React, { useState } from "react";
import { api, fmtDate, fmtTime, label } from "../api";
import { Busy, Chip, EligibilityChip, Err, Section, useLoad } from "../ui";

export function ReviewQueue({ onOpenApp }: { onOpenApp: (id: string) => void }) {
  const [apps, , err] = useLoad<any[]>(() => api("/applications"));
  const queue = apps?.filter(a => ["interested", "preparing", "ready_for_review"].includes(a.status)) || [];
  return <Section title="Application review and autofill queue">
    <Err msg={err} />
    <p className="muted">Each job you add is prepared ahead of time: form answers from your confirmed profile and saved answers, plus a cover-letter draft. Nothing is ever submitted for you.</p>
    <table><thead><tr><th>Company</th><th>Role</th><th>Status</th><th>Prefilled</th><th>Needs your answer</th><th></th></tr></thead>
      <tbody>{queue.map(a => <tr key={a.id}><td>{a.job.company}</td><td>{a.job.title}</td><td>{label(a.status)}</td>
        <td>{a.prefill?.filled ?? "…"}</td><td>{a.prefill ? <b>{a.prefill.needs_answer}</b> : "…"}</td>
        <td><button className="primary" onClick={() => onOpenApp(a.id)}>Review</button></td></tr>)}</tbody></table>
    {apps && !queue.length && <p className="muted">Queue is empty.</p>}
  </Section>;
}

export function ApplicationDetail({ id, onBack }: { id: string; onBack: () => void }) {
  const [a, reload, err] = useLoad<any>(() => api(`/applications/${id}`), [id]);
  const [pending, setPending] = useState<{ cid: string; label: string } | null>(null);
  if (!a) return <Section title="Application"><Err msg={err} />Loading…</Section>;
  const fields: any[] = a.prefill?.fields || [];

  async function editField(i: number, value: string, lbl: string) {
    const r = await api(`/applications/${id}/prefill/fields`, { method: "PUT", body: { index: i, value } });
    if (r.correction_id) setPending({ cid: r.correction_id, label: lbl });
    reload();
  }
  async function decide(decision: string) {
    if (pending) await api(`/corrections/${pending.cid}`, { body: { decision } });
    setPending(null); reload();
  }
  async function setStatus(status: string) { await api(`/applications/${id}`, { method: "PATCH", body: { status } }); reload(); }

  return <>
    <Section title={`${a.job.title} · ${a.job.company}`} right={<button onClick={onBack}>Back</button>}>
      <div className="row">
        <EligibilityChip label={a.job.eligibility} evidence={a.job.eligibility_evidence} />
        <span>{[a.job.city, a.job.state].filter(Boolean).join(", ")} · {label(a.job.remote_mode)}</span>
        <span>Status: <b>{label(a.status)}</b></span>
        <a className="btn primary" href={a.job.apply_url} target="_blank" rel="noreferrer">Open application site</a>
        {a.status !== "ready_for_review" && a.status !== "submitted" && <button onClick={() => setStatus("ready_for_review")}>Mark ready for review</button>}
        {a.status !== "submitted" && <button onClick={() => confirm("Confirm you submitted this application yourself on the employer's site?") && setStatus("submitted")}>I submitted it</button>}
      </div>
      {a.duplicate_warnings?.length > 0 && <div className="warn">Related roles you track at this company: {a.duplicate_warnings.map((w: any) => `${w.title} (${label(w.status)})`).join("; ")}</div>}
    </Section>

    <Section title="Prefilled application" right={<button onClick={async () => { await api(`/applications/${id}/prefill`, { body: {} }); setTimeout(reload, 2500); }}>Rebuild</button>}>
      {!a.prefill && <p className="muted">Preparing… refresh in a moment.</p>}
      {a.prefill && <p className="muted">Form source: {a.prefill.form_source === "greenhouse_api" ? "the employer's actual Greenhouse form" : "standard application fields"} · prepared {fmtTime(a.prefill.prepared_at)}. Copy each value into the form. Only confirmed profile facts and answers you approved are used.</p>}
      {pending && <div className="note">Save your answer for “{pending.label}” for future applications?{" "}
        <button onClick={() => decide("save_default")}>Use as my default</button>
        <button onClick={() => decide("save_role_specific")}>Only for this type of role</button>
        <button onClick={() => decide("save_company")}>Only for {a.job.company}</button>
        <button onClick={() => decide("one_time")}>Just this once</button></div>}
      <table><thead><tr><th>Question</th><th>Value</th><th>Source</th><th></th></tr></thead>
        <tbody>{fields.map((f, i) => <FieldRow key={i} f={f} onSave={v => editField(i, v, f.label)} />)}</tbody></table>
    </Section>

    <CoverLetters app={a} reload={reload} />

    <Section title="History">
      <ul>{a.history.map((h: any) => <li key={h.id}>{fmtTime(h.created_at)}: {label(h.from_status) || "new"} → <b>{label(h.to_status)}</b> <span className="muted">({h.changed_by}{h.reason ? `, ${h.reason}` : ""})</span></li>)}</ul>
      {a.emails.length > 0 && <><b>Emails</b><ul>{a.emails.map((e: any) => <li key={e.id}>{fmtDate(e.received_at)} · {label(e.classification)} · {e.summary} <span className="muted">{e.sender_domain}</span></li>)}</ul></>}
      <NotesEditor a={a} reload={reload} />
    </Section>
  </>;
}

function FieldRow({ f, onSave }: { f: any; onSave: (v: string) => void }) {
  const [v, setV] = useState<string>(f.value ?? "");
  const kind = { filled: "eligible", needs_answer: "needs_verification", sensitive: "flag", document: "neutral" }[f.status as string] || "neutral";
  return <tr>
    <td>{f.label}{f.required && <span className="req"> *</span>} <Chip kind={kind}>{label(f.status)}</Chip>{f.note && <div className="muted">{f.note}</div>}</td>
    <td>{f.options?.length ? <select value={v} onChange={e => setV(e.target.value)}><option value="">—</option>{f.options.map((o: string) => <option key={o}>{o}</option>)}</select>
      : <input value={v} onChange={e => setV(e.target.value)} placeholder={f.status === "sensitive" ? "Optional self-identification" : ""} />}</td>
    <td className="muted">{f.source || ""}</td>
    <td>{v !== (f.value ?? "") ? <button className="primary" onClick={() => onSave(v)}>Save</button>
      : v ? <button onClick={() => navigator.clipboard.writeText(v)}>Copy</button> : null}</td>
  </tr>;
}

function CoverLetters({ app, reload }: { app: any; reload: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string>();
  const [tone, setTone] = useState("professional");
  const [length, setLength] = useState("short");
  const latest = app.cover_letters[0];
  const [body, setBody] = useState<string>("");
  const [style, setStyle] = useState("");
  React.useEffect(() => { setBody(latest?.body || ""); }, [latest?.id]);

  async function gen() { setBusy(true); setErr(undefined); try { await api(`/applications/${app.id}/cover-letters`, { body: { tone, length } }); reload(); } catch (e: any) { setErr(e.message); } setBusy(false); }
  async function save(accept = false) { await api(`/cover-letters/${latest.id}`, { method: "PUT", body: { body, accept_flagged: accept, remember_style: style || null } }); setStyle(""); reload(); }
  async function approve() { try { await api(`/cover-letters/${latest.id}/approve`, { body: {} }); reload(); } catch (e: any) { setErr(e.message); } }

  return <Section title="Cover letter" right={<>
    <select value={tone} onChange={e => setTone(e.target.value)}>{["professional", "warm", "direct", "formal"].map(t => <option key={t}>{t}</option>)}</select>
    <select value={length} onChange={e => setLength(e.target.value)}><option value="short">Short</option><option value="medium">Medium</option></select>
    <button onClick={gen} disabled={busy}>{latest ? "Redraft" : "Draft"}</button><Busy on={busy} /></>}>
    <Err msg={err} />
    {!latest && <p className="muted">No draft yet. Drafts use only facts you confirmed on the Profile screen.</p>}
    {latest && <>
      <p><Chip kind={latest.state === "approved" ? "eligible" : "needs_verification"}>{latest.state === "approved" ? `Approved v${latest.version}` : `DRAFT v${latest.version}`}</Chip>
        {" "}<a href={`/api/cover-letters/${latest.id}/download`}>Download .docx</a></p>
      {latest.unsupported_sentences?.length > 0 && <div className="warn"><b>These sentences are not backed by a confirmed fact.</b> Edit them, or accept them if they are true:
        <ul>{latest.unsupported_sentences.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul></div>}
      <textarea rows={16} value={body} onChange={e => setBody(e.target.value)} />
      <input placeholder="Optional: remember a style preference for future drafts (e.g. 'shorter opening, no exclamation marks')" value={style} onChange={e => setStyle(e.target.value)} />
      <div className="row">
        <button onClick={() => save(false)} disabled={body === latest.body && !style}>Save edit as new version</button>
        {latest.unsupported_sentences?.length > 0 && <button onClick={() => save(true)}>Save and accept flagged sentences as true</button>}
        <button className="primary" onClick={approve} disabled={latest.state === "approved" || body !== latest.body}>Approve for this application</button>
      </div></>}
  </Section>;
}

function NotesEditor({ a, reload }: { a: any; reload: () => void }) {
  const [notes, setNotes] = useState(a.notes || "");
  const [rec, setRec] = useState(a.recruiter_name || "");
  return <div className="row">
    <input placeholder="Recruiter name" value={rec} onChange={e => setRec(e.target.value)} />
    <input placeholder="Notes" value={notes} onChange={e => setNotes(e.target.value)} style={{ flex: 1 }} />
    <button onClick={async () => { await api(`/applications/${a.id}`, { method: "PATCH", body: { notes, recruiter_name: rec } }); reload(); }}>Save notes</button>
  </div>;
}
