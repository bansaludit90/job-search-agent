"""Cover letters grounded in confirmed facts only.

The model must tag each sentence with the fact ids it relies on. A checker then
flags sentences that cite no fact (other than greetings/closings and statements
taken from the job description). Flagged drafts cannot be approved until the user
edits or explicitly accepts each flagged sentence."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .llm.base import get_llm
from .models import Application, CoverLetter, Preferences, utcnow
from .pipeline.profile_view import confirmed_facts

SCHEMA = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "paragraph": {"type": "integer"},
                    "fact_ids": {"type": "array", "items": {"type": "string"}},
                    "kind": {"type": "string", "enum": ["candidate_claim", "job_reference", "connective", "greeting_or_closing"]},
                },
                "required": ["text", "paragraph", "fact_ids", "kind"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["sentences"],
    "additionalProperties": False,
}

SYSTEM = """You write entry-level finance and consulting cover letters for one candidate.
Hard rules:
- Every statement about the candidate must come from the FACTS list and cite their ids in fact_ids.
- Never invent achievements, numbers, skills, contacts, coursework, or knowledge of the company.
- Statements about the employer or role may only restate the JOB DESCRIPTION (kind=job_reference).
- If the facts do not support a requirement, do not claim it; leave it out.
- Concise, specific, professional U.S. business style. No cliches, no flattery.
Return the letter as ordered sentences with paragraph numbers starting at 0."""

LENGTH = {"short": "3 paragraphs, about 200-250 words", "medium": "4 paragraphs, about 300-350 words"}


def generate(s: Session, app: Application, tone: str | None = None, length: str | None = None,
             template_text: str | None = None, extra_instructions: str | None = None) -> CoverLetter:
    prefs = s.execute(select(Preferences)).scalars().first()
    tone = tone or (prefs.cover_letter_tone if prefs else "professional")
    length = length or (prefs.cover_letter_length if prefs else "short")
    facts = confirmed_facts(s)
    if not facts:
        raise ValueError("Confirm at least your resume facts before drafting a cover letter")
    fact_lines = "\n".join(f"[{f.id}] {f.key}: {f.value}" for f in facts
                           if not f.key.startswith(("contact.phone", "contact.email", "authorization.", "eeo.")))
    job = app.job
    style = (prefs.cover_letter_style_notes if prefs and prefs.cover_letter_style_notes else "")
    tmpl = ("Follow this template structure:\n" + template_text) if template_text else ""
    style_line = ("Style preferences from past edits: " + style) if style else ""
    prompt = f"""FACTS (id, key, value):
{fact_lines}

JOB: {job.title} at {job.company.name} ({job.city or ''} {job.state or ''})
JOB DESCRIPTION:
{(job.description_text or '')[:10000]}

Tone: {tone}. Length: {LENGTH.get(length, LENGTH['short'])}.
{tmpl}
{style_line}
{extra_instructions or ''}"""
    out = get_llm().json(SYSTEM, prompt, SCHEMA, max_tokens=6000)
    body, unsupported = assemble(out["sentences"], {f.id for f in facts}, job.description_text or "")
    used = sorted({fid for snt in out["sentences"] for fid in snt["fact_ids"] if fid in {f.id for f in facts}})
    prev = s.execute(select(CoverLetter).where(CoverLetter.application_id == app.id)
                     .order_by(CoverLetter.version.desc())).scalars().first()
    cl = CoverLetter(application_id=app.id, tone=tone, length=length, body=body,
                     version=(prev.version + 1) if prev else 1, facts_used=used, unsupported_sentences=unsupported)
    s.add(cl); s.flush()
    audit.record(s, "agent", "cover_letter.drafted", "cover_letter", cl.id,
                 {"application_id": app.id, "version": cl.version, "unsupported": len(unsupported)})
    return cl


def assemble(sentences: list[dict], valid_ids: set[str], job_desc: str) -> tuple[str, list[str]]:
    paras: dict[int, list[str]] = {}
    unsupported = []
    jd = re.sub(r"\s+", " ", job_desc.lower())
    for snt in sentences:
        t = snt["text"].strip()
        paras.setdefault(snt["paragraph"], []).append(t)
        if snt["kind"] == "candidate_claim" and not any(f in valid_ids for f in snt["fact_ids"]):
            unsupported.append(t)
        elif snt["kind"] == "job_reference":
            # Employer claims must echo the job description; check that its key words appear there.
            words = [w for w in re.findall(r"[a-z]{6,}", t.lower())]
            if words and sum(w in jd for w in words) / len(words) < 0.4:
                unsupported.append(t)
    body = "\n\n".join(" ".join(paras[k]) for k in sorted(paras))
    return body, unsupported


def save_edit(s: Session, cl: CoverLetter, new_body: str, accept_flagged: bool = False) -> CoverLetter:
    """A user edit creates a new version. The user is the author of their own text,
    so edited drafts clear the unsupported list only when they accept it."""
    nv = CoverLetter(application_id=cl.application_id, template_id=cl.template_id, tone=cl.tone, length=cl.length,
                     body=new_body, version=cl.version + 1, facts_used=cl.facts_used,
                     unsupported_sentences=[] if accept_flagged else
                     [x for x in cl.unsupported_sentences if x in new_body])
    s.add(nv); s.flush()
    audit.record(s, "user", "cover_letter.edited", "cover_letter", nv.id, {"version": nv.version})
    return nv


def approve(s: Session, cl: CoverLetter, app: Application) -> CoverLetter:
    if cl.unsupported_sentences:
        raise ValueError("Edit or accept the flagged sentences before approving")
    cl.state, cl.approved_at = "approved", utcnow()
    app.cover_letter_id = cl.id
    audit.record(s, "user", "cover_letter.approved", "cover_letter", cl.id, {"application_id": app.id})
    return cl
