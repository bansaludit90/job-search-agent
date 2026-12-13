"""Append-only, hash-chained audit log. Each row's hash covers the previous hash,
so any edit or deletion breaks the chain and `verify_chain` reports it."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AuditLog, utcnow
from .redact import redact_obj

GENESIS = "0" * 64


def _digest(prev: str, row: dict) -> str:
    return hashlib.sha256((prev + json.dumps(row, sort_keys=True, default=str)).encode()).hexdigest()


def record(s: Session, actor: str, action: str, target_type: str | None = None,
           target_id: str | None = None, details: dict | None = None,
           approval_id: str | None = None, outcome: str = "ok") -> AuditLog:
    last = s.execute(select(AuditLog).order_by(AuditLog.seq.desc()).limit(1)).scalar_one_or_none()
    prev = last.hash if last else GENESIS
    at = utcnow()
    clean = redact_obj(details or {})
    body = {"at": at.isoformat(), "actor": actor, "action": action, "target_type": target_type,
            "target_id": target_id, "details": clean, "approval_id": approval_id, "outcome": outcome}
    row = AuditLog(at=at, actor=actor, action=action, target_type=target_type, target_id=target_id,
                   details=clean, approval_id=approval_id, outcome=outcome, prev_hash=prev,
                   hash=_digest(prev, body))
    s.add(row)
    s.flush()
    return row


def verify_chain(s: Session) -> tuple[bool, int | None]:
    prev = GENESIS
    for r in s.execute(select(AuditLog).order_by(AuditLog.seq)).scalars():
        at = r.at.isoformat() if r.at.tzinfo else r.at.replace(tzinfo=__import__("datetime").timezone.utc).isoformat()
        body = {"at": at, "actor": r.actor, "action": r.action, "target_type": r.target_type,
                "target_id": r.target_id, "details": r.details, "approval_id": r.approval_id,
                "outcome": r.outcome}
        if r.prev_hash != prev or _digest(prev, body) != r.hash:
            return False, r.seq
        prev = r.hash
    return True, None
