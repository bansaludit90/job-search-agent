"""The approval gate. Irreversible actions require a fresh, single-use approval
bound to a hash of the exact payload. The server refuses the action otherwise."""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta

from sqlalchemy.orm import Session

from . import audit
from .config import settings
from .models import Approval, utcnow

IRREVERSIBLE = {"submit_application", "send_email", "send_message", "upload_document",
                "accept_terms", "start_assessment", "payment", "delete_data"}


class ApprovalRequired(Exception):
    pass


def payload_hash(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def request(s: Session, action_type: str, target_type: str, target_id: str, summary: str, payload) -> Approval:
    if action_type not in IRREVERSIBLE:
        raise ValueError(f"{action_type} is not a gated action")
    a = Approval(action_type=action_type, target_type=target_type, target_id=target_id, summary=summary,
                 payload_hash=payload_hash(payload),
                 expires_at=utcnow() + timedelta(minutes=settings.approval_ttl_minutes))
    s.add(a); s.flush()
    audit.record(s, "agent", "approval.requested", target_type, target_id,
                 {"action_type": action_type, "summary": summary}, approval_id=a.id)
    return a


def decide(s: Session, approval_id: str, approve: bool) -> Approval:
    a = s.get(Approval, approval_id)
    if not a or a.decision != "pending":
        raise ValueError("Approval not pending")
    if _expired(a):
        a.decision = "expired"
    else:
        a.decision = "approved" if approve else "denied"
    a.decided_at = utcnow()
    audit.record(s, "user", f"approval.{a.decision}", a.target_type, a.target_id,
                 {"action_type": a.action_type}, approval_id=a.id)
    return a


def _expired(a: Approval) -> bool:
    exp = a.expires_at if a.expires_at.tzinfo else a.expires_at.replace(tzinfo=__import__("datetime").timezone.utc)
    return utcnow() > exp


def consume(s: Session, approval_id: str | None, action_type: str, target_id: str, payload) -> Approval:
    """Call immediately before performing a gated action. Raises unless a matching,
    unexpired, unused approval exists. Marks it consumed so it cannot be replayed."""
    if not approval_id:
        raise ApprovalRequired(f"{action_type} needs your approval")
    a = s.get(Approval, approval_id)
    ok = (a is not None and a.decision == "approved" and a.action_type == action_type
          and a.target_id == target_id and a.payload_hash == payload_hash(payload) and not _expired(a))
    if not ok:
        audit.record(s, "agent", "approval.rejected_use", "approval", approval_id,
                     {"action_type": action_type}, outcome="blocked")
        raise ApprovalRequired(f"{action_type}: approval missing, expired, used, or for different content")
    a.decision = "consumed"
    return a
