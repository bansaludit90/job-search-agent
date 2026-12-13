"""Answer library: classify application questions, find the best saved answer,
and learn from the user's corrections with an explicit scope."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .models import Answer, FieldCorrection, utcnow

CATEGORIES = [
    ("sponsorship_future", r"(?:now or in the future|future).{0,60}sponsor|sponsor.{0,60}(?:future|h-?1b)"),
    ("sponsorship_now", r"require.{0,40}sponsor|need.{0,30}sponsor|visa sponsorship"),
    ("work_authorization", r"(?:legally )?authori[sz]ed to work|work authori[sz]ation|eligible to work"),
    ("relocation", r"relocat"),
    ("salary", r"salary|compensation expectation|desired pay"),
    ("start_date", r"start date|when can you start|available to start"),
    ("graduation", r"graduat"),
    ("gpa", r"\bgpa\b|grade point"),
    ("referral", r"referr|how did you hear|source"),
    ("previous_employment", r"previously (?:worked|employed)|former employee"),
    ("non_compete", r"non-?compete|restrictive covenant"),
    ("age", r"18 years|at least 18"),
    ("background_check", r"background check|criminal"),
    ("eeo_gender", r"\bgender\b|\bsex\b"),
    ("eeo_race", r"race|ethnicity|hispanic"),
    ("eeo_veteran", r"veteran"),
    ("eeo_disability", r"disabilit"),
    ("linkedin", r"linkedin"),
    ("website", r"website|portfolio"),
    ("location_current", r"where are you located|current location|city"),
    ("why_company", r"why (?:do you want|are you interested)|interest in"),
]
SENSITIVE_CATEGORIES = {"eeo_gender", "eeo_race", "eeo_veteran", "eeo_disability", "background_check"}


def categorize(question: str) -> str:
    q = question.lower()
    for cat, pat in CATEGORIES:
        if re.search(pat, q):
            return cat
    return "other"


def normalized_key(question: str) -> str:
    q = re.sub(r"[^a-z0-9 ]", " ", question.lower())
    q = re.sub(r"\b(please|kindly|the|a|an|you|your|do|are|is|of|to|in|for|this|position|role)\b", " ", q)
    return re.sub(r"\s+", " ", q).strip()[:255]


def find_answer(s: Session, question: str, company: str | None = None, role_family: str | None = None) -> Answer | None:
    """Most specific approved answer wins: company > role_type > default. Matches by exact
    normalized question first, then by category (except 'other')."""
    key, cat = normalized_key(question), categorize(question)
    rows = s.execute(select(Answer).where(Answer.approved_at.is_not(None), Answer.scope != "one_time")).scalars().all()

    def rank(a: Answer):
        if a.scope == "company" and company and (a.scope_value or "").lower() == company.lower():
            return 0
        if a.scope == "role_type" and role_family and a.scope_value == role_family:
            return 1
        if a.scope == "default":
            return 2
        return None

    for matcher in (lambda a: a.normalized_key == key, lambda a: cat != "other" and a.question_category == cat):
        cands = [(rank(a), a) for a in rows if matcher(a) and rank(a) is not None]
        if cands:
            return sorted(cands, key=lambda t: t[0])[0][1]
    return None


def save_answer(s: Session, question: str, answer: str, scope: str = "default", scope_value: str | None = None,
                category: str | None = None) -> Answer:
    key = normalized_key(question)
    existing = s.execute(select(Answer).where(Answer.normalized_key == key, Answer.scope == scope,
                                              Answer.scope_value == scope_value)).scalar_one_or_none()
    if existing:
        existing.answer, existing.approved_at = answer, utcnow()
        a = existing
    else:
        a = Answer(question_text=question, question_category=category or categorize(question), normalized_key=key,
                   answer=answer, scope=scope, scope_value=scope_value, approved_at=utcnow())
        s.add(a)
    s.flush()
    audit.record(s, "user", "answer.saved", "answer", a.id, {"category": a.question_category, "scope": scope})
    return a


def resolve_correction(s: Session, correction_id: str, decision: str, company: str | None, role_family: str | None,
                       question: str | None = None) -> FieldCorrection:
    """decision: save_default | save_role_specific | save_company | one_time"""
    c = s.get(FieldCorrection, correction_id)
    c.decision = decision
    q = question or c.field_label
    if decision == "save_default":
        save_answer(s, q, c.user_value or "", "default")
    elif decision == "save_role_specific":
        save_answer(s, q, c.user_value or "", "role_type", role_family)
    elif decision == "save_company":
        save_answer(s, q, c.user_value or "", "company", company)
    audit.record(s, "user", "correction.resolved", "field_correction", c.id, {"decision": decision})
    return c
