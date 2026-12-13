import json

from app import answers, applications, prefill, profile
from app.models import Company, PrefillPacket, ProfileFact
from app.pipeline.discovery import ingest
from app.pipeline.normalize import normalize_company
from app.sources.base import RawJob


def test_conflicting_facts_and_confirmation(s):
    a = profile.propose_fact(s, "education[0].gpa", "3.8", "extraction")
    b = profile.propose_fact(s, "education[0].gpa", "3.7", "extraction")
    assert b.status == "conflicting" and s.get(ProfileFact, a.id).status == "conflicting"
    profile.update_fact(s, b.id, None, "confirmed")
    assert s.get(ProfileFact, a.id).status == "rejected"
    assert s.get(ProfileFact, b.id).status == "confirmed"


def test_answer_scoping(s):
    answers.save_answer(s, "Will you require sponsorship now or in the future?", "Yes", "default")
    answers.save_answer(s, "Are you willing to relocate?", "Yes", "default")
    answers.save_answer(s, "Are you willing to relocate?", "No", "company", "Acme")
    assert answers.find_answer(s, "Are you willing to relocate?", "Acme").answer == "No"
    assert answers.find_answer(s, "Are you willing to relocate?", "Other").answer == "Yes"
    # Category match on different wording
    a = answers.find_answer(s, "Do you now or in the future need visa sponsorship (H-1B)?", "Other")
    assert a and a.answer == "Yes"


def _app(s):
    c = Company(name="Acme", normalized_name=normalize_company("Acme"), ats_type="lever", ats_board_token="acme")
    s.add(c); s.flush()
    j, _ = ingest(s, RawJob("lever", "1", "Acme", "Strategy Analyst", "Boston, MA", "https://jobs.lever.co/acme/1",
                            "Entry level."), c, {}, {})
    app, warns = applications.create(s, j.id)
    return app


def test_prefill_uses_confirmed_facts_and_answers(s):
    for k, v in {"contact.name": "Test Person", "contact.email": "t@example.com",
                 "education[0].school": "Indiana University", "education[0].gpa": "3.9"}.items():
        f = profile.propose_fact(s, k, v, "user"); profile.update_fact(s, f.id, None, "confirmed")
    profile.propose_fact(s, "contact.phone", "555", "extraction")  # unconfirmed: must not be used
    answers.save_answer(s, "Will you now or in the future require sponsorship?", "Yes", "default")
    app = _app(s)
    pk = prefill.prepare(s, app, adapters=None)
    fields = {f["label"]: f for f in json.loads(pk.fields_json)}
    assert fields["First name"]["value"] == "Test" and fields["First name"]["status"] == "filled"
    assert fields["School"]["value"] == "Indiana University"
    assert fields["Phone"]["status"] == "needs_answer"
    sp = fields["Will you now or in the future require sponsorship for employment visa status (e.g., H-1B)?"]
    assert sp["value"] == "Yes"
    assert fields["Are you legally authorized to work in the United States?"]["status"] == "needs_answer"
    assert pk.unknown_count >= 2


def test_sensitive_questions_never_auto_filled(s):
    answers.save_answer(s, "What is your gender?", "Prefer not to say", "default")
    app = _app(s)
    fields = prefill.build_fields(s, [{"label": "What is your gender?", "type": "multi_value_single_select",
                                       "options": ["Male", "Female", "Decline to self-identify"]}], "Acme", None)
    assert fields[0]["status"] == "sensitive"


def test_duplicate_application_warning(s):
    app = _app(s)
    again, warns = applications.create(s, app.job_id)
    assert again is None and warns[0]["kind"] == "same_role"
