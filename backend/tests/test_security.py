import pytest

from app import approvals, audit
from app.models import AuditLog
from app.redact import redact, redact_obj


def test_approval_gate(s):
    with pytest.raises(approvals.ApprovalRequired):
        approvals.consume(s, None, "submit_application", "app1", {"a": 1})
    a = approvals.request(s, "submit_application", "application", "app1", "Submit to Acme", {"a": 1})
    with pytest.raises(approvals.ApprovalRequired):  # pending, not approved
        approvals.consume(s, a.id, "submit_application", "app1", {"a": 1})
    approvals.decide(s, a.id, True)
    with pytest.raises(approvals.ApprovalRequired):  # content changed after approval
        approvals.consume(s, a.id, "submit_application", "app1", {"a": 2})
    approvals.consume(s, a.id, "submit_application", "app1", {"a": 1})
    with pytest.raises(approvals.ApprovalRequired):  # single use
        approvals.consume(s, a.id, "submit_application", "app1", {"a": 1})


def test_non_gated_action_rejected(s):
    with pytest.raises(ValueError):
        approvals.request(s, "read_email", "x", "y", "z", {})


def test_audit_chain_detects_tampering(s):
    for i in range(3):
        audit.record(s, "user", f"act{i}", details={"n": i})
    s.flush()
    assert audit.verify_chain(s) == (True, None)
    row = s.query(AuditLog).filter_by(action="act1").one()
    row.details = {"n": 99}
    s.flush()
    ok, seq = audit.verify_chain(s)
    assert not ok and seq == row.seq


def test_redaction():
    t = redact("Reach me at jane.doe@gmail.com or (317) 555-1234, token ya29.abcDEF")
    assert "gmail" not in t and "555" not in t and "ya29" not in t
    assert redact_obj({"refresh_token": "x", "note": "a@b.co"}) == {"refresh_token": "[redacted]", "note": "[email]"}


def test_sensitive_fields_encrypted_at_rest(s):
    from sqlalchemy import text
    from app import profile
    profile.propose_fact(s, "education[0].gpa", "3.9", source="user")
    s.flush()
    raw = s.execute(text("select value from profile_facts")).scalar_one()
    assert "3.9" not in raw
