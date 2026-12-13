"""HTTP API for the local dashboard."""
from __future__ import annotations

import csv
import io
import json
import threading
import zipfile
from datetime import date, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import (answers as answers_svc, applications as apps_svc, approvals, audit, coverletter, crypto,
                prefill, profile as profile_svc, scheduler)
from ..config import settings
from ..db import DB_MODE, get_db, session_scope
from ..llm.base import LLMUnavailable, get_llm, set_llm
from ..models import (APPLICATION_STATUSES, Answer, Application, ApplicationStatusHistory, Approval, AuditLog,
                      Company, Connection, CoverLetter, DailyList, Document, EmailMessage, FieldCorrection, Job,
                      JobEligibility, JobFlag, JobScore, JobSighting, Notification, Preferences, PrefillPacket,
                      ProfileFact, ProfileFactHistory, Run, WorkAuthorization, utcnow)
from . import schemas as S

r = APIRouter(prefix="/api")


def _row(o, exclude=()):
    return {c.name: getattr(o, c.name) for c in o.__table__.columns if c.name not in exclude}


# ---------------- status ----------------

@r.get("/status")
def status(s: Session = Depends(get_db)):
    from .. import db
    llm = get_llm()
    return {
        "db_mode": db.DB_MODE, "llm": llm.name, "llm_model": settings.llm_model if llm.name == "claude" else None,
        "timezone": settings.timezone, "next_runs": scheduler.next_runs(),
        "gmail_connected": crypto.get_secret("gmail-token") is not None,
        "gmail_client_uploaded": crypto.get_secret("gmail-client-config") is not None,
        "counts": {
            "jobs_open": s.scalar(select(func.count()).select_from(Job).where(Job.status == "open")),
            "applications": s.scalar(select(func.count()).select_from(Application)),
            "facts_to_confirm": s.scalar(select(func.count()).select_from(ProfileFact).where(
                ProfileFact.status.in_(["needs_confirmation", "conflicting"]))),
            "emails_to_review": s.scalar(select(func.count()).select_from(EmailMessage).where(EmailMessage.review_state == "needs_review")),
            "approvals_pending": s.scalar(select(func.count()).select_from(Approval).where(Approval.decision == "pending")),
            "companies_with_boards": s.scalar(select(func.count()).select_from(Company).where(Company.ats_status == "ok")),
        },
    }


# ---------------- documents & profile ----------------

@r.get("/documents")
def list_documents(s: Session = Depends(get_db)):
    return [_row(d, exclude=("stored_path", "text_content")) for d in
            s.execute(select(Document).order_by(Document.created_at.desc())).scalars()]


@r.post("/documents")
async def upload_document(kind: str = Form(...), label: str | None = Form(None), extract: bool = Form(True),
                          file: UploadFile = File(...), s: Session = Depends(get_db)):
    if kind not in {"resume", "cover_template", "transcript", "linkedin_export", "auth_doc", "other"}:
        raise HTTPException(400, "unknown document kind")
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(413, "file too large (25 MB max)")
    doc = profile_svc.save_document(s, kind, file.filename or "upload", data, label)
    facts = []
    if extract and kind in {"resume", "transcript", "linkedin_export"}:
        facts = profile_svc.extract_facts(s, doc)
    return {"document": _row(doc, exclude=("stored_path", "text_content")), "facts_proposed": len(facts),
            "llm_available": get_llm().name != "none"}


@r.patch("/documents/{doc_id}")
def patch_document(doc_id: str, body: dict, s: Session = Depends(get_db)):
    d = s.get(Document, doc_id) or _404()
    if "is_approved_for_upload" in body:
        d.is_approved_for_upload = bool(body["is_approved_for_upload"])
        audit.record(s, "user", "document.approval_changed", "document", d.id, {"approved": d.is_approved_for_upload})
    if "label" in body:
        d.label = body["label"]
    return _row(d, exclude=("stored_path", "text_content"))


@r.get("/documents/{doc_id}/download")
def download_document(doc_id: str, s: Session = Depends(get_db)):
    d = s.get(Document, doc_id) or _404()
    audit.record(s, "user", "document.downloaded", "document", d.id)
    return Response(profile_svc.read_document(d), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{d.filename}"'})


@r.post("/documents/{doc_id}/extract")
def extract_document(doc_id: str, s: Session = Depends(get_db)):
    d = s.get(Document, doc_id) or _404()
    if get_llm().name == "none":
        raise HTTPException(409, "Connect Claude on the Connections screen to extract facts")
    return {"facts_proposed": len(profile_svc.extract_facts(s, d))}


@r.get("/facts")
def list_facts(s: Session = Depends(get_db)):
    out = []
    for f in s.execute(select(ProfileFact).where(ProfileFact.status != "rejected").order_by(ProfileFact.key)).scalars():
        row = _row(f)
        out.append(row)
    return out


@r.post("/facts")
def add_fact(body: S.FactIn, s: Session = Depends(get_db)):
    f = profile_svc.propose_fact(s, body.key, body.value, source="user", uncertain=False)
    return _row(profile_svc.update_fact(s, f.id, None, "confirmed"))


@r.patch("/facts/{fact_id}")
def patch_fact(fact_id: str, body: S.FactPatch, s: Session = Depends(get_db)):
    if body.status and body.status not in {"confirmed", "rejected", "needs_confirmation"}:
        raise HTTPException(400, "bad status")
    return _row(profile_svc.update_fact(s, fact_id, body.value, body.status))


@r.get("/facts/history")
def fact_history(s: Session = Depends(get_db)):
    return [_row(h) for h in s.execute(select(ProfileFactHistory).order_by(ProfileFactHistory.created_at.desc()).limit(500)).scalars()]


@r.get("/work-authorization")
def get_wa(s: Session = Depends(get_db)):
    w = s.execute(select(WorkAuthorization)).scalars().first()
    return _row(w) if w else None


@r.put("/work-authorization")
def put_wa(body: S.WorkAuthIn, s: Session = Depends(get_db)):
    w = s.execute(select(WorkAuthorization)).scalars().first() or WorkAuthorization(auth_type=body.auth_type)
    for k, v in body.model_dump().items():
        setattr(w, k, v)
    s.add(w)
    audit.record(s, "user", "work_authorization.updated", "work_authorization", None, {})
    return _row(w)


@r.get("/preferences")
def get_prefs(s: Session = Depends(get_db)):
    p = s.execute(select(Preferences)).scalars().first()
    if not p:
        p = Preferences(); s.add(p); s.flush()
    return _row(p)


@r.put("/preferences")
def put_prefs(body: S.PrefsIn, s: Session = Depends(get_db)):
    p = s.execute(select(Preferences)).scalars().first() or Preferences()
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    s.add(p)
    scheduler.reschedule_discovery(body.discovery_hour)
    audit.record(s, "user", "preferences.updated")
    return _row(p)


# ---------------- answers ----------------

@r.get("/answers")
def list_answers(s: Session = Depends(get_db)):
    return [_row(a) for a in s.execute(select(Answer).order_by(Answer.question_category)).scalars()]


@r.post("/answers")
def add_answer(body: S.AnswerIn, s: Session = Depends(get_db)):
    return _row(answers_svc.save_answer(s, body.question_text, body.answer, body.scope, body.scope_value, body.category))


@r.delete("/answers/{answer_id}")
def delete_answer(answer_id: str, s: Session = Depends(get_db)):
    a = s.get(Answer, answer_id) or _404()
    s.delete(a)
    audit.record(s, "user", "answer.deleted", "answer", answer_id)
    return {"ok": True}


# ---------------- companies & jobs ----------------

@r.get("/companies")
def list_companies(s: Session = Depends(get_db)):
    return [_row(c) for c in s.execute(select(Company).order_by(Company.name)).scalars()]


@r.post("/companies")
def add_company(body: S.CompanyIn, s: Session = Depends(get_db)):
    from ..sources.companies import add_from_url, upsert_company
    c = add_from_url(s, body.name, body.url) if body.url else None
    if c is None:
        if body.url:
            raise HTTPException(400, "Could not detect a Greenhouse, Lever or Ashby board in that URL")
        c = upsert_company(s, body.name, body.industry, body.ats_type, body.token)
    if body.domain:
        c.domain = body.domain
    audit.record(s, "user", "company.added", "company", c.id, {"name": c.name})
    return _row(c)


@r.delete("/companies/{cid}")
def delete_company(cid: str, s: Session = Depends(get_db)):
    c = s.get(Company, cid) or _404()
    c.ats_status = "disabled"
    return {"ok": True}


def _job_out(s: Session, j: Job, full: bool = False) -> dict:
    el = s.execute(select(JobEligibility).where(JobEligibility.job_id == j.id)).scalar_one_or_none()
    sc = s.execute(select(JobScore).where(JobScore.job_id == j.id)).scalar_one_or_none()
    fl = [{"flag": f.flag, "reason": f.reason} for f in s.execute(select(JobFlag).where(JobFlag.job_id == j.id)).scalars()]
    srcs = [x.source_name for x in s.execute(select(JobSighting).where(JobSighting.job_id == j.id)).scalars()]
    app = s.execute(select(Application).where(Application.job_id == j.id)).scalars().first()
    out = {k: v for k, v in _row(j).items() if full or k != "description_text"}
    out.update({
        "company": j.company.name, "company_industry": j.company.industry,
        "eligibility": el.label if el else "needs_verification", "eligibility_evidence": el.evidence_quote if el else None,
        "eligibility_source": el.evidence_url if el else None, "eligibility_method": el.method if el else None,
        "eligibility_checked_at": el.checked_at if el else None,
        "fit_score": sc.fit_score if sc else None, "fit_rationale": sc.rationale if sc else None,
        "flags": fl, "sources": sorted(set(srcs)), "application_id": app.id if app else None,
        "application_status": app.status if app else None,
    })
    return out


def _filtered_jobs(s: Session, list_: str, q: str | None, state: str | None, remote: str | None,
                   eligibility: str | None, min_score: int | None, industry: str | None, include_flagged: bool):
    today = datetime.now(settings.tz).date()
    if list_ == "today":
        dl = s.execute(select(DailyList).where(DailyList.list_date == today)).scalar_one_or_none() or \
            s.execute(select(DailyList).order_by(DailyList.list_date.desc())).scalars().first()
        ids = dl.job_ids if dl else []
        jobs = [s.get(Job, i) for i in ids]
        jobs = [j for j in jobs if j]
    else:
        stmt = select(Job).where(Job.hidden.is_(False))
        if list_ == "saved":
            stmt = stmt.where(Job.saved.is_(True))
        jobs = list(s.execute(stmt.order_by(Job.first_seen_at.desc()).limit(2000)).scalars())
    out = []
    for j in jobs:
        o = _job_out(s, j)
        if q and q.lower() not in f"{o['title']} {o['company']} {o.get('city') or ''}".lower():
            continue
        if state and o["state"] != state.upper():
            continue
        if remote and o["remote_mode"] != remote:
            continue
        if eligibility and o["eligibility"] != eligibility:
            continue
        if min_score and (o["fit_score"] or 0) < min_score:
            continue
        if industry and o["company_industry"] != industry:
            continue
        if not include_flagged and list_ != "today" and any(f["flag"] in ("suspicious", "not_us") for f in o["flags"]):
            continue
        out.append(o)
    if list_ != "today":
        out.sort(key=lambda o: ({"eligible": 0, "needs_verification": 1, "ineligible": 2}[o["eligibility"]], -(o["fit_score"] or 0)))
    return out


@r.get("/jobs")
def list_jobs(list: str = "today", q: str | None = None, state: str | None = None, remote: str | None = None,
              eligibility: str | None = None, min_score: int | None = None, industry: str | None = None,
              include_flagged: bool = False, s: Session = Depends(get_db)):
    jobs = _filtered_jobs(s, list, q, state, remote, eligibility, min_score, industry, include_flagged)
    dl = s.execute(select(DailyList).order_by(DailyList.list_date.desc())).scalars().first()
    return {"jobs": jobs, "daily_list": {"date": dl.list_date, "counts": dl.counts} if dl else None}


CSV_COLS = ["company", "title", "city", "state", "remote_mode", "sources", "apply_url", "posted_at", "deadline",
            "comp_min", "comp_max", "comp_period", "eligibility", "eligibility_evidence", "eligibility_source",
            "requirements_summary", "fit_score", "fit_rationale", "application_status", "first_seen_at"]


@r.get("/jobs/export.csv")
def export_jobs(list: str = "today", s: Session = Depends(get_db)):
    jobs = _filtered_jobs(s, list, None, None, None, None, None, None, True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_COLS, extrasaction="ignore")
    w.writeheader()
    for j in jobs:
        w.writerow({**j, "sources": ";".join(j["sources"])})
    audit.record(s, "user", "jobs.exported", details={"list": list, "rows": len(jobs)})
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="jobs-{list}-{date.today()}.csv"'})


@r.get("/jobs/{job_id}")
def get_job(job_id: str, s: Session = Depends(get_db)):
    return _job_out(s, s.get(Job, job_id) or _404(), full=True)


@r.patch("/jobs/{job_id}")
def patch_job(job_id: str, body: S.JobPatch, s: Session = Depends(get_db)):
    j = s.get(Job, job_id) or _404()
    if body.saved is not None:
        j.saved = body.saved
    if body.hidden is not None:
        j.hidden = body.hidden
    if body.eligibility_label:
        el = s.execute(select(JobEligibility).where(JobEligibility.job_id == j.id)).scalar_one_or_none()
        if not el:
            el = JobEligibility(job_id=j.id, label=body.eligibility_label, method="manual"); s.add(el)
        el.label, el.method, el.checked_at = body.eligibility_label, "manual", utcnow()
        el.evidence_quote = body.eligibility_note or "Verified by you"
    audit.record(s, "user", "job.updated", "job", j.id, body.model_dump(exclude_none=True))
    return _job_out(s, j)


# ---------------- runs ----------------

def _bg(fn):
    threading.Thread(target=fn, daemon=True).start()


@r.post("/runs/discovery")
def run_discovery_now():
    _bg(scheduler.discovery_job)
    return {"started": True}


@r.post("/runs/email-scan")
def run_email_now():
    if crypto.get_secret("gmail-token") is None:
        raise HTTPException(409, "Connect Gmail first")
    _bg(scheduler.email_job)
    return {"started": True}


@r.get("/runs")
def list_runs(s: Session = Depends(get_db)):
    return {"runs": [_row(x) for x in s.execute(select(Run).order_by(Run.started_at.desc()).limit(100)).scalars()],
            "next_runs": scheduler.next_runs()}


# ---------------- applications ----------------

def _prepare_async(app_id: str, draft_letter: bool):
    from ..sources.registry import adapters
    with session_scope() as s:
        app = s.get(Application, app_id)
        if not app:
            return
        prefill.prepare(s, app, adapters())
    if draft_letter and get_llm().name != "none":
        try:
            with session_scope() as s:
                app = s.get(Application, app_id)
                if not s.execute(select(CoverLetter).where(CoverLetter.application_id == app_id)).scalars().first():
                    coverletter.generate(s, app)
                if app.status == "interested":
                    apps_svc.set_status(s, app, "preparing", "agent", "prefill and cover letter drafted")
        except (LLMUnavailable, ValueError) as e:
            with session_scope() as s:
                audit.record(s, "agent", "cover_letter.skipped", "application", app_id, {"reason": str(e)[:200]})


def _app_out(s: Session, a: Application, full=False) -> dict:
    o = _row(a)
    o["job"] = _job_out(s, a.job, full=full)
    pk = s.execute(select(PrefillPacket).where(PrefillPacket.application_id == a.id)).scalar_one_or_none()
    o["prefill"] = ({"form_source": pk.form_source, "filled": pk.filled_count, "needs_answer": pk.unknown_count,
                     "prepared_at": pk.prepared_at, **({"fields": json.loads(pk.fields_json)} if full else {})} if pk else None)
    if full:
        o["history"] = [_row(h) for h in s.execute(select(ApplicationStatusHistory).where(
            ApplicationStatusHistory.application_id == a.id).order_by(ApplicationStatusHistory.created_at)).scalars()]
        o["cover_letters"] = [_row(c) for c in s.execute(select(CoverLetter).where(
            CoverLetter.application_id == a.id).order_by(CoverLetter.version.desc())).scalars()]
        o["emails"] = [_row(e) for e in s.execute(select(EmailMessage).where(
            EmailMessage.matched_application_id == a.id).order_by(EmailMessage.received_at.desc())).scalars()]
        o["corrections"] = [_row(c) for c in s.execute(select(FieldCorrection).where(
            FieldCorrection.application_id == a.id, FieldCorrection.decision == "pending")).scalars()]
        o["duplicate_warnings"] = [w for w in apps_svc.duplicate_warnings(s, a.job) if w["application_id"] != a.id]
    return o


@r.get("/applications")
def list_apps(status: str | None = None, s: Session = Depends(get_db)):
    stmt = select(Application).order_by(Application.updated_at.desc())
    if status:
        stmt = stmt.where(Application.status == status)
    return [_app_out(s, a) for a in s.execute(stmt).scalars()]


@r.post("/applications")
def create_app(body: S.AppIn, s: Session = Depends(get_db)):
    app, warns = apps_svc.create(s, body.job_id, force=body.force)
    if app is None:
        raise HTTPException(409, {"message": "Possible duplicate application", "warnings": warns})
    s.commit()
    _bg(lambda: _prepare_async(app.id, True))
    return {"application": _app_out(s, app), "warnings": warns}


@r.get("/applications/export.csv")
def export_apps(s: Session = Depends(get_db)):
    buf = io.StringIO()
    cols = ["company", "title", "location", "apply_url", "status", "applied_at", "recruiter_name", "resume",
            "cover_letter_version", "follow_up_date", "notes", "last_email"]
    w = csv.DictWriter(buf, fieldnames=cols); w.writeheader()
    for a in s.execute(select(Application)).scalars():
        res = s.get(Document, a.resume_document_id) if a.resume_document_id else None
        cl = s.get(CoverLetter, a.cover_letter_id) if a.cover_letter_id else None
        em = s.execute(select(EmailMessage).where(EmailMessage.matched_application_id == a.id)
                       .order_by(EmailMessage.received_at.desc())).scalars().first()
        w.writerow({"company": a.job.company.name, "title": a.job.title,
                    "location": ", ".join(filter(None, [a.job.city, a.job.state])) + f" ({a.job.remote_mode})",
                    "apply_url": a.job.apply_url, "status": a.status, "applied_at": a.applied_at,
                    "recruiter_name": a.recruiter_name, "resume": f"{res.filename} v{res.version}" if res else "",
                    "cover_letter_version": cl.version if cl else "", "follow_up_date": a.follow_up_date,
                    "notes": a.notes or "", "last_email": f"{em.classification} {em.received_at:%Y-%m-%d}" if em else ""})
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="applications-{date.today()}.csv"'})


@r.get("/applications/{app_id}")
def get_app(app_id: str, s: Session = Depends(get_db)):
    return _app_out(s, s.get(Application, app_id) or _404(), full=True)


@r.patch("/applications/{app_id}")
def patch_app(app_id: str, body: S.AppPatch, s: Session = Depends(get_db)):
    a = s.get(Application, app_id) or _404()
    data = body.model_dump(exclude_none=True)
    st = data.pop("status", None)
    for k, v in data.items():
        setattr(a, k, v)
    if st:
        apps_svc.set_status(s, a, st, "user", "set in dashboard")
    if data:
        audit.record(s, "user", "application.updated", "application", a.id, {"fields": list(data)})
    return _app_out(s, a)


@r.post("/applications/{app_id}/prefill")
def rebuild_prefill(app_id: str):
    _bg(lambda: _prepare_async(app_id, False))
    return {"started": True}


@r.put("/applications/{app_id}/prefill/fields")
def edit_prefill_field(app_id: str, body: S.FieldEdit, s: Session = Depends(get_db)):
    """User fills or corrects a field. Corrections are queued so the user can choose
    whether to save them as a default, role-specific, company-specific or one-time answer."""
    pk = s.execute(select(PrefillPacket).where(PrefillPacket.application_id == app_id)).scalar_one_or_none() or _404()
    fields = json.loads(pk.fields_json)
    if not 0 <= body.index < len(fields):
        raise HTTPException(400, "bad field index")
    f = fields[body.index]
    old = f.get("value")
    f["value"], f["source"] = body.value, "user"
    if f["status"] in ("needs_answer", "filled"):
        f["status"] = "filled"
    pk.fields_json = json.dumps(fields)
    pk.filled_count = sum(x["status"] == "filled" for x in fields)
    pk.unknown_count = sum(x["status"] == "needs_answer" for x in fields)
    corr = None
    if old != body.value and f["status"] != "document":
        corr = FieldCorrection(application_id=app_id, field_label=f["label"], proposed_value=old, user_value=body.value)
        s.add(corr); s.flush()
    audit.record(s, "user", "prefill.field_edited", "application", app_id, {"field": f["label"][:80]})
    return {"field": f, "correction_id": corr.id if corr else None}


@r.post("/corrections/{cid}")
def resolve_correction(cid: str, body: S.CorrectionDecision, s: Session = Depends(get_db)):
    c = s.get(FieldCorrection, cid) or _404()
    a = s.get(Application, c.application_id)
    answers_svc.resolve_correction(s, cid, body.decision, a.job.company.name, a.job.role_family)
    return {"ok": True}


# ---------------- cover letters ----------------

@r.post("/applications/{app_id}/cover-letters")
def gen_letter(app_id: str, body: S.CoverLetterGen, s: Session = Depends(get_db)):
    a = s.get(Application, app_id) or _404()
    tmpl = None
    if body.template_id:
        d = s.get(Document, body.template_id)
        tmpl = d.text_content if d else None
    try:
        cl = coverletter.generate(s, a, body.tone, body.length, tmpl, body.instructions)
    except LLMUnavailable as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return _row(cl)


@r.put("/cover-letters/{cl_id}")
def edit_letter(cl_id: str, body: S.CoverLetterEdit, s: Session = Depends(get_db)):
    cl = s.get(CoverLetter, cl_id) or _404()
    nv = coverletter.save_edit(s, cl, body.body, body.accept_flagged)
    if body.remember_style:
        p = s.execute(select(Preferences)).scalars().first() or Preferences()
        p.cover_letter_style_notes = ((p.cover_letter_style_notes or "") + "\n" + body.remember_style).strip()[-2000:]
        s.add(p)
    return _row(nv)


@r.post("/cover-letters/{cl_id}/approve")
def approve_letter(cl_id: str, s: Session = Depends(get_db)):
    cl = s.get(CoverLetter, cl_id) or _404()
    a = s.get(Application, cl.application_id)
    try:
        coverletter.approve(s, cl, a)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return _row(cl)


@r.get("/cover-letters/{cl_id}/download")
def download_letter(cl_id: str, s: Session = Depends(get_db)):
    cl = s.get(CoverLetter, cl_id) or _404()
    a = s.get(Application, cl.application_id)
    import docx
    d = docx.Document()
    for para in cl.body.split("\n\n"):
        d.add_paragraph(para)
    buf = io.BytesIO(); d.save(buf)
    name = f"Cover Letter - {a.job.company.name} - v{cl.version}{'' if cl.state == 'approved' else ' DRAFT'}.docx"
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------- email ----------------

@r.get("/emails")
def list_emails(review: bool = False, s: Session = Depends(get_db)):
    stmt = select(EmailMessage).order_by(EmailMessage.received_at.desc()).limit(300)
    if review:
        stmt = stmt.where(EmailMessage.review_state == "needs_review")
    out = []
    for e in s.execute(stmt).scalars():
        o = _row(e)
        if e.matched_application_id:
            a = s.get(Application, e.matched_application_id)
            o["application"] = {"company": a.job.company.name, "title": a.job.title, "status": a.status} if a else None
        o["open_link"] = f"https://mail.google.com/mail/u/0/#all/{e.provider_message_id}" if e.provider == "gmail" else None
        out.append(o)
    return out


@r.post("/emails/{eid}/resolve")
def resolve_email(eid: str, body: S.EmailResolve, s: Session = Depends(get_db)):
    e = s.get(EmailMessage, eid) or _404()
    if body.action == "dismiss":
        e.review_state = "dismissed"
    elif body.action == "apply":
        a = s.get(Application, body.application_id or e.matched_application_id or "") or _404()
        apps_svc.set_status(s, a, body.status or e.proposed_status, "user", f"confirmed from email ({e.classification})", e.id)
        e.matched_application_id, e.review_state = a.id, "applied"
    audit.record(s, "user", "email.resolved", "email", e.id, {"action": body.action})
    return _row(e)


# ---------------- connections ----------------

@r.get("/connections")
def list_connections(s: Session = Depends(get_db)):
    return [_row(c) for c in s.execute(select(Connection).order_by(Connection.connected_at.desc())).scalars()]


@r.post("/connections/gmail/client")
async def upload_gmail_client(file: UploadFile = File(...)):
    from ..mail.gmail import GmailProvider
    try:
        GmailProvider().store_client_config((await file.read()).decode())
    except (ValueError, json.JSONDecodeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@r.post("/connections/gmail/connect")
def connect_gmail(s: Session = Depends(get_db)):
    from datetime import datetime as dt
    from ..mail.gmail import GmailProvider
    try:
        info = GmailProvider().connect_interactive()
    except Exception as e:
        raise HTTPException(400, f"Gmail connection failed: {type(e).__name__}")
    for c in s.execute(select(Connection).where(Connection.provider == "gmail", Connection.revoked_at.is_(None))).scalars():
        c.revoked_at = utcnow()
    c = Connection(provider="gmail", account_label=info["account"] or "Gmail", scopes_granted=info["scopes"],
                   data_sources_enabled={"status_updates": True, "job_alert_links": True},
                   expires_at=dt.fromisoformat(info["expires_hint"]), token_ref="gmail-token")
    s.add(c)
    audit.record(s, "user", "connection.added", "connection", None, {"provider": "gmail", "scopes": info["scopes"]})
    return _row(c)


@r.post("/connections/anthropic")
def connect_anthropic(body: S.SecretIn, s: Session = Depends(get_db)):
    crypto.set_secret("anthropic-api-key", body.value.strip())
    set_llm(None)
    for c in s.execute(select(Connection).where(Connection.provider == "anthropic", Connection.revoked_at.is_(None))).scalars():
        c.revoked_at = utcnow()
    c = Connection(provider="anthropic", account_label=f"Claude API ({settings.llm_model})", scopes_granted=["messages"],
                   data_sources_enabled={"profile_facts": True, "job_descriptions": True, "email_snippets": True},
                   token_ref="anthropic-api-key")
    s.add(c)
    audit.record(s, "user", "connection.added", "connection", None, {"provider": "anthropic"})
    return _row(c)


@r.patch("/connections/{cid}")
def toggle_sources(cid: str, body: S.SourceToggle, s: Session = Depends(get_db)):
    c = s.get(Connection, cid) or _404()
    c.data_sources_enabled = body.data_sources_enabled
    audit.record(s, "user", "connection.sources_changed", "connection", c.id, body.data_sources_enabled)
    return _row(c)


@r.delete("/connections/{cid}")
def disconnect(cid: str, s: Session = Depends(get_db)):
    c = s.get(Connection, cid) or _404()
    if c.provider == "gmail":
        from ..mail.gmail import GmailProvider
        GmailProvider().disconnect()
    elif c.provider == "anthropic":
        crypto.delete_secret("anthropic-api-key")
        set_llm(None)
    c.revoked_at = utcnow()
    audit.record(s, "user", "connection.revoked", "connection", c.id, {"provider": c.provider})
    return {"ok": True}


# ---------------- approvals, audit, notifications ----------------

@r.get("/approvals")
def list_approvals(s: Session = Depends(get_db)):
    return [_row(a) for a in s.execute(select(Approval).order_by(Approval.requested_at.desc()).limit(200)).scalars()]


@r.post("/approvals/{aid}")
def decide_approval(aid: str, body: S.Decision, s: Session = Depends(get_db)):
    try:
        return _row(approvals.decide(s, aid, body.approve))
    except ValueError as e:
        raise HTTPException(409, str(e))


@r.get("/audit")
def list_audit(limit: int = 300, s: Session = Depends(get_db)):
    return [_row(a) for a in s.execute(select(AuditLog).order_by(AuditLog.seq.desc()).limit(min(limit, 2000))).scalars()]


@r.get("/audit/verify")
def verify_audit(s: Session = Depends(get_db)):
    ok, seq = audit.verify_chain(s)
    return {"intact": ok, "first_bad_seq": seq}


@r.get("/notifications")
def list_notifications(s: Session = Depends(get_db)):
    return [_row(n) for n in s.execute(select(Notification).order_by(Notification.created_at.desc()).limit(50)).scalars()]


@r.post("/notifications/read")
def read_notifications(s: Session = Depends(get_db)):
    for n in s.execute(select(Notification).where(Notification.read.is_(False))).scalars():
        n.read = True
    return {"ok": True}


# ---------------- data controls ----------------

EXPORT_MODELS = [Document, ProfileFact, ProfileFactHistory, WorkAuthorization, Preferences, Answer, Company, Job,
                 JobEligibility, JobFlag, JobScore, Application, ApplicationStatusHistory, CoverLetter, EmailMessage,
                 Connection, Approval, AuditLog, Run]


@r.get("/data/export")
def export_all(s: Session = Depends(get_db)):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for M in EXPORT_MODELS:
            rows = [_row(o, exclude=("stored_path", "token_ref")) for o in s.execute(select(M)).scalars()]
            z.writestr(f"{M.__tablename__}.json", json.dumps(rows, default=str, indent=1))
        for d in s.execute(select(Document)).scalars():
            z.writestr(f"documents/{d.id}-{d.filename}", profile_svc.read_document(d))
    audit.record(s, "user", "data.exported")
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="jobagent-export-{date.today()}.zip"'})


@r.post("/data/delete-all/request")
def request_delete_all(s: Session = Depends(get_db)):
    a = approvals.request(s, "delete_data", "all", "all", "Delete every stored record, document and connection",
                          {"scope": "all"})
    return _row(a)


@r.post("/data/delete-all/{aid}")
def delete_all(aid: str, s: Session = Depends(get_db)):
    try:
        approvals.consume(s, aid, "delete_data", "all", {"scope": "all"})
    except approvals.ApprovalRequired as e:
        raise HTTPException(403, str(e))
    from ..mail.gmail import GmailProvider
    GmailProvider().disconnect()
    crypto.delete_secret("anthropic-api-key"); crypto.delete_secret("gmail-client-config")
    for d in s.execute(select(Document)).scalars():
        try:
            import os; os.remove(d.stored_path)
        except OSError:
            pass
    for M in reversed(EXPORT_MODELS + [Notification, PrefillPacket, FieldCorrection, JobSighting, DailyList]):
        if M is AuditLog:
            continue
        s.query(M).delete()
    s.query(AuditLog).delete()
    s.flush()
    audit.record(s, "user", "data.deleted_all", approval_id=aid)
    set_llm(None)
    return {"ok": True}


def _404():
    raise HTTPException(404, "not found")
