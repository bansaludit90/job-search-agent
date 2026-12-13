"""Daily email scan. Covers everything since the last successful scan, so a missed
midnight run (computer asleep) is caught up at the next run."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import applications, audit
from ..models import Application, Connection, EmailMessage, Run, utcnow
from ..sources.companies import add_from_url
from .classify import STATUS_FOR, classify, match_application

AUTO_APPLY_MIN_CONFIDENCE = 0.85
BOARD_LINK = re.compile(r"https?://(?:boards|job-boards)\.greenhouse\.io/[\w-]+|https?://jobs\.lever\.co/[\w.-]+|https?://jobs\.ashbyhq\.com/[\w.%-]+")


def last_success(s: Session) -> datetime:
    r = s.execute(select(Run).where(Run.task == "email_scan", Run.status == "ok")
                  .order_by(Run.started_at.desc())).scalars().first()
    if r:
        t = r.started_at if r.started_at.tzinfo else r.started_at.replace(tzinfo=timezone.utc)
        return t - timedelta(minutes=30)  # overlap; duplicates are skipped by message id
    return utcnow() - timedelta(days=30)


def scan(s: Session, provider, use_llm: bool = True, since: datetime | None = None) -> dict:
    since = since or last_success(s)
    apps = s.execute(select(Application).where(Application.status.notin_(["withdrawn"]))).scalars().all()
    stats = {"seen": 0, "job_related": 0, "auto_updated": 0, "needs_review": 0, "boards_found": 0}
    for item in provider.list_since(since):
        stats["seen"] += 1
        if s.execute(select(EmailMessage).where(EmailMessage.provider == item.provider,
                                                EmailMessage.provider_message_id == item.message_id)).scalar_one_or_none():
            continue
        c = classify(item.subject, item.body_text, item.sender_email, use_llm=use_llm)
        if c.category == "not_job_related":
            continue  # nothing stored for personal mail
        stats["job_related"] += 1
        em = EmailMessage(provider=item.provider, provider_message_id=item.message_id, thread_id=item.thread_id,
                          sender_domain=item.sender_email.split("@")[-1], sender_name=item.sender_name[:255],
                          received_at=item.received_at, subject_hash=hashlib.sha256(item.subject.encode()).hexdigest(),
                          summary=c.summary, classification=c.category, confidence=c.confidence,
                          evidence_sentence=c.evidence)
        s.add(em); s.flush()
        if c.category == "job_alert":
            for url in set(BOARD_LINK.findall(item.body_text)):
                if add_from_url(s, url.rstrip("/").split("/")[-1], url):
                    stats["boards_found"] += 1
            continue
        target = STATUS_FOR.get(c.category)
        if not target:
            if c.category in ("recruiter_outreach", "other_job_related"):
                em.review_state = "needs_review"; stats["needs_review"] += 1
            continue
        app, reason = match_application(item.subject, item.body_text, item.sender_email, item.sender_name, apps,
                                        c.company, c.role_title)
        em.proposed_status = target
        if app:
            em.matched_application_id = app.id
        if app and c.confidence >= AUTO_APPLY_MIN_CONFIDENCE and applications.is_forward(app.status, target):
            applications.set_status(s, app, target, "agent", f"email: {c.category} ({reason})", em.id)
            em.review_state = "applied"; stats["auto_updated"] += 1
        else:
            em.review_state = "needs_review"; stats["needs_review"] += 1
    conn = s.execute(select(Connection).where(Connection.provider == provider.name,
                                              Connection.revoked_at.is_(None))).scalars().first()
    if conn:
        conn.last_used_at = utcnow()
    audit.record(s, "scheduler", "email.scanned", details=stats)
    return stats
