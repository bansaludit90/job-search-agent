"""Prefill packets: prepared when a job enters the to-do list.

For Greenhouse jobs the real form questions come from the public API. For other
boards the packet covers the standard fields every application asks. Each field
carries its value, where the value came from, and a status:
  filled        - from a confirmed profile fact or an approved answer
  needs_answer  - nothing saved; the user must answer
  sensitive     - EEO/self-identification; never auto-filled without explicit opt-in
  document      - a file upload; the user picks an approved document
"""
from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .answers import SENSITIVE_CATEGORIES, categorize, find_answer
from .models import Application, Document, PrefillPacket, utcnow
from .pipeline.profile_view import facts_by_key
from .sources.base import SourceError

STANDARD_FIELDS = [
    ("first_name", "First name"), ("last_name", "Last name"), ("email", "Email"), ("phone", "Phone"),
    ("location", "Current location"), ("linkedin", "LinkedIn profile"), ("school", "School"),
    ("degree", "Degree"), ("major", "Major"), ("graduation", "Graduation date"), ("gpa", "GPA"),
    ("resume", "Resume/CV"), ("cover_letter", "Cover letter"),
    ("work_authorization", "Are you legally authorized to work in the United States?"),
    ("sponsorship_future", "Will you now or in the future require sponsorship for employment visa status (e.g., H-1B)?"),
]


def _profile_value(name_or_label: str, facts: dict) -> tuple[str | None, str | None]:
    """Map a field to a confirmed fact. Returns (value, fact_key)."""
    n = name_or_label.lower()
    full = facts.get("contact.name", "")
    parts = full.split()
    table = [
        (r"first.?name|given name|^first$", parts[0] if parts else None, "contact.name"),
        (r"last.?name|surname|family name|^last$", parts[-1] if len(parts) > 1 else None, "contact.name"),
        (r"^name$|full name", full or None, "contact.name"),
        (r"e-?mail", facts.get("contact.email"), "contact.email"),
        (r"phone|mobile", facts.get("contact.phone"), "contact.phone"),
        (r"linkedin", facts.get("contact.linkedin_url"), "contact.linkedin_url"),
        (r"current location|^location|city", ", ".join(filter(None, [facts.get("contact.city"), facts.get("contact.state")])) or None, "contact.city"),
        (r"school|university|college", facts.get("education[0].school"), "education[0].school"),
        (r"degree", facts.get("education[0].degree"), "education[0].degree"),
        (r"major|field of study|discipline", facts.get("education[0].major"), "education[0].major"),
        (r"graduat", facts.get("education[0].graduation"), "education[0].graduation"),
        (r"\bgpa\b|grade point", facts.get("education[0].gpa"), "education[0].gpa"),
    ]
    for pat, val, key in table:
        if re.search(pat, n):
            return val, key
    return None, None


def build_fields(s: Session, questions: list[dict], company: str, role_family: str | None) -> list[dict]:
    facts = facts_by_key(s)
    resume = s.execute(select(Document).where(Document.kind == "resume", Document.is_approved_for_upload.is_(True))
                       .order_by(Document.created_at.desc())).scalars().first()
    out = []
    for q in questions:
        label, name, ftype = q.get("label", ""), q.get("name") or "", q.get("type") or "text"
        cat = "eeo" if q.get("category_hint") == "eeo" else categorize(label)
        field = {"label": label, "name": name, "type": ftype, "required": q.get("required", False),
                 "options": q.get("options") or [], "category": cat, "value": None, "source": None,
                 "status": "needs_answer"}
        if ftype in ("input_file",) or re.search(r"resume|cv\b|cover letter", label, re.I):
            field["status"] = "document"
            if re.search(r"resume|cv\b", label, re.I) and resume:
                field["value"], field["source"] = resume.filename, f"document:{resume.id}"
            elif re.search(r"cover letter", label, re.I):
                field["source"] = "cover_letter:pending_approval"
        elif cat in SENSITIVE_CATEGORIES or cat == "eeo":
            field["status"] = "sensitive"
            a = find_answer(s, label, company, role_family)
            if a:
                field["value"], field["source"] = a.answer, f"answer:{a.id}"
        else:
            a = find_answer(s, label, company, role_family)
            if a:
                field["value"], field["source"], field["status"] = a.answer, f"answer:{a.id}", "filled"
            else:
                v, key = _profile_value(name or label, facts)
                if v is None and name:
                    v, key = _profile_value(label, facts)
                if v:
                    field["value"], field["source"], field["status"] = v, f"fact:{key}", "filled"
        if field["options"] and field["value"] and field["status"] == "filled":
            match = next((o for o in field["options"] if o and o.lower() == str(field["value"]).lower()), None)
            if not match:
                match = next((o for o in field["options"] if o and str(field["value"]).lower() in o.lower()), None)
            if match:
                field["value"] = match
            else:
                field["status"], field["note"] = "needs_answer", "saved answer does not match the form's options"
        out.append(field)
    return out


def prepare(s: Session, app: Application, adapters: dict | None = None) -> PrefillPacket:
    job = app.job
    questions, form_source = None, "standard_fields"
    if adapters and job.company.ats_type == "greenhouse":
        from .models import JobSighting
        sight = s.execute(select(JobSighting).where(JobSighting.job_id == job.id,
                                                    JobSighting.source_name == "greenhouse")).scalars().first()
        if sight and sight.external_id:
            try:
                questions = adapters["greenhouse"].questions(job.company.ats_board_token, sight.external_id)
                form_source = "greenhouse_api"
            except (SourceError, Exception):
                questions = None
    if not questions:
        questions = [{"label": label, "name": name, "type": "input_file" if name in ("resume", "cover_letter") else "text",
                      "required": name not in ("gpa", "linkedin")} for name, label in STANDARD_FIELDS]
    fields = build_fields(s, questions, job.company.name, job.role_family)
    pk = s.execute(select(PrefillPacket).where(PrefillPacket.application_id == app.id)).scalar_one_or_none()
    if pk is None:
        pk = PrefillPacket(application_id=app.id, form_source=form_source, fields_json="[]")
        s.add(pk)
    pk.form_source = form_source
    pk.fields_json = json.dumps(fields)
    pk.filled_count = sum(f["status"] == "filled" for f in fields)
    pk.unknown_count = sum(f["status"] == "needs_answer" for f in fields)
    pk.prepared_at = utcnow()
    s.flush()
    audit.record(s, "agent", "prefill.prepared", "application", app.id,
                 {"form_source": form_source, "filled": pk.filled_count, "needs_answer": pk.unknown_count})
    return pk
