"""Application tracker: creation with duplicate warnings, status transitions with history."""
from __future__ import annotations

import difflib

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .models import APPLICATION_STATUSES, Application, ApplicationStatusHistory, Job

PIPELINE_ORDER = {s: i for i, s in enumerate(
    ["interested", "preparing", "ready_for_review", "submitted", "assessment_requested", "interviewing", "offer"])}
TERMINAL = {"rejected", "withdrawn", "closed_no_response", "offer"}


def duplicate_warnings(s: Session, job: Job) -> list[dict]:
    """Same job already tracked, or a closely related role at the same company."""
    out = []
    for a in s.execute(select(Application).join(Job).where(Job.company_id == job.company_id)).scalars():
        if a.job_id == job.id:
            out.append({"kind": "same_role", "application_id": a.id, "title": a.job.title, "status": a.status})
            continue
        r = difflib.SequenceMatcher(None, a.job.normalized_title, job.normalized_title).ratio()
        if r > 0.75 or (a.job.role_family and a.job.role_family == job.role_family):
            out.append({"kind": "related_role", "application_id": a.id, "title": a.job.title,
                        "status": a.status, "similarity": round(r, 2)})
    return out


def create(s: Session, job_id: str, status: str = "interested", force: bool = False) -> tuple[Application | None, list[dict]]:
    job = s.get(Job, job_id)
    if not job:
        raise KeyError(job_id)
    warns = duplicate_warnings(s, job)
    if any(w["kind"] == "same_role" for w in warns):
        return None, warns
    if warns and not force:
        return None, warns
    app = Application(job_id=job.id, status=status)
    s.add(app); s.flush()
    s.add(ApplicationStatusHistory(application_id=app.id, from_status=None, to_status=status,
                                   reason="added to tracker", changed_by="user"))
    job.saved = True
    audit.record(s, "user", "application.created", "application", app.id, {"status": status})
    return app, warns


def set_status(s: Session, app: Application, to: str, actor: str, reason: str | None = None,
               evidence_email_id: str | None = None) -> None:
    if to not in APPLICATION_STATUSES:
        raise ValueError(f"unknown status {to}")
    if to == "submitted" and actor != "user" and app.status not in ("ready_for_review", "preparing", "interested"):
        return
    frm = app.status
    if frm == to:
        return
    app.status = to
    if to == "submitted" and not app.applied_at:
        from datetime import date
        app.applied_at = date.today()
    s.add(ApplicationStatusHistory(application_id=app.id, from_status=frm, to_status=to, reason=reason,
                                   evidence_email_id=evidence_email_id, changed_by=actor))
    audit.record(s, actor, "application.status_changed", "application", app.id,
                 {"from": frm, "to": to, "reason": reason})


def is_forward(frm: str, to: str) -> bool:
    """Email-driven updates may only move forward or into a terminal state."""
    if frm in TERMINAL and frm != "offer":
        return False
    if to in ("rejected",):
        return frm not in ("offer",)
    return PIPELINE_ORDER.get(to, -1) > PIPELINE_ORDER.get(frm, -1)
