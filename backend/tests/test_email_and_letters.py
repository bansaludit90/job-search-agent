from datetime import datetime, timezone

import pytest

from app import applications, coverletter
from app.mail.base import MailItem
from app.mail.classify import classify
from app.mail.scan import scan
from app.models import Company, CoverLetter, EmailMessage
from app.pipeline.discovery import ingest
from app.pipeline.normalize import normalize_company
from app.sources.base import RawJob


def test_classifier_rules():
    assert classify("Update on your application", "Unfortunately, we will not be moving forward.", "no-reply@greenhouse.io").category == "rejection"
    assert classify("Thank you for applying", "We have received your application for Analyst.", "a@lever.co").category == "confirmation"
    assert classify("Next steps", "Please complete the HireVue video interview.", "x@hirevue.com").category == "assessment"
    assert classify("Interview", "We would like to invite you to a first-round interview.", "r@acme.com").category == "interview"
    assert classify("Dinner?", "See you tonight", "friend@gmail.com", use_llm=False).category == "not_job_related"


class FakeMail:
    name = "gmail"

    def __init__(self, items):
        self.items = items

    def list_since(self, since):
        return iter(self.items)


def _item(mid, subj, body, sender="no-reply@acme.com"):
    return MailItem("gmail", mid, None, "Acme Recruiting", sender, subj, datetime.now(timezone.utc), body)


def _apps(s):
    out = []
    for name, title in (("Acme", "Strategy Analyst"), ("Beta Partners", "Financial Analyst")):
        c = Company(name=name, normalized_name=normalize_company(name), domain=name.split()[0].lower() + ".com")
        s.add(c); s.flush()
        j, _ = ingest(s, RawJob("lever", name, name, title, "Boston, MA", "u" + name, "Entry level."), c, {}, {})
        a, _ = applications.create(s, j.id); applications.set_status(s, a, "submitted", "user")
        out.append(a)
    return out


def test_scan_updates_clear_cases_and_flags_ambiguous(s):
    acme, beta = _apps(s)
    items = [
        _item("1", "Your Strategy Analyst application at Acme", "Unfortunately, we will not be moving forward with your application."),
        _item("2", "Hello", "We would like to invite you to an interview.", sender="someone@recruiter-agency.com"),
        _item("3", "Lunch", "see you", sender="friend@gmail.com"),
    ]
    stats = scan(s, FakeMail(items), use_llm=False)
    assert acme.status == "rejected"
    assert stats["auto_updated"] == 1 and stats["needs_review"] == 1
    assert s.query(EmailMessage).count() == 2  # personal email not stored
    # rescanning is idempotent
    scan(s, FakeMail(items), use_llm=False)
    assert s.query(EmailMessage).count() == 2


def test_status_never_moves_backward(s):
    acme, _ = _apps(s)
    applications.set_status(s, acme, "interviewing", "user")
    scan(s, FakeMail([_item("9", "Acme application received", "Thank you for applying to Strategy Analyst at Acme.")]), use_llm=False)
    assert acme.status == "interviewing"


def test_cover_letter_flags_unsupported_claims(s):
    body, flagged = coverletter.assemble([
        {"text": "Dear Hiring Team,", "paragraph": 0, "fact_ids": [], "kind": "greeting_or_closing"},
        {"text": "I built a DCF model at Firm X.", "paragraph": 1, "fact_ids": ["f1"], "kind": "candidate_claim"},
        {"text": "I led a $50M deal.", "paragraph": 1, "fact_ids": [], "kind": "candidate_claim"},
    ], {"f1"}, "")
    assert flagged == ["I led a $50M deal."]
    assert "Dear Hiring Team," in body


def test_cannot_approve_flagged_letter(s):
    acme, _ = _apps(s)
    cl = CoverLetter(application_id=acme.id, tone="p", length="short", body="x", unsupported_sentences=["bad"])
    s.add(cl); s.flush()
    with pytest.raises(ValueError):
        coverletter.approve(s, cl, acme)
    nv = coverletter.save_edit(s, cl, "fixed text")
    coverletter.approve(s, nv, acme)
    assert acme.cover_letter_id == nv.id
