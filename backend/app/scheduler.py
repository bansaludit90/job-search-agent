"""Scheduled jobs (APScheduler, persistent store, local timezone).

- discovery: daily at the configured hour
- email_scan: daily at 12:00 AM America/Indiana/Indianapolis
- digest: daily at 7:00 AM
- recheck: every 3 days

Each run writes a `runs` row, retries up to 3 times with backoff, and notifies on
final failure. `coalesce` + `misfire_grace_time` make a run that was missed while
the computer slept fire once at wake."""
from __future__ import annotations

import logging
import time
import traceback
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import func, select

from . import audit
from .config import settings
from .db import session_scope
from .models import Application, DailyList, EmailMessage, Run, utcnow
from .notify import notify
from .redact import redact

log = logging.getLogger(__name__)
_sched: BackgroundScheduler | None = None
RETRY_DELAYS = [60, 300, 900]


def run_task(task: str, fn, attempts: int = 3, delays=RETRY_DELAYS) -> dict | None:
    """Run fn(session) with a run record, retries and failure notification.
    A run of the same task already in progress is skipped (no overlap)."""
    with session_scope() as s:
        running = s.execute(select(Run).where(Run.task == task, Run.status == "running")).scalars().first()
        if running and (utcnow() - (running.started_at if running.started_at.tzinfo else running.started_at.replace(tzinfo=utcnow().tzinfo))).total_seconds() < 3 * 3600:
            log.info("skip %s: already running", task)
            return None
    for attempt in range(1, attempts + 1):
        with session_scope() as s:
            run = Run(task=task, attempt=attempt, status="running"); s.add(run); s.flush(); run_id = run.id
        try:
            with session_scope() as s:
                result = fn(s)
                r = s.get(Run, run_id)
                r.status = "partial" if result and result.get("errors") else "ok"
                r.summary = {k: v for k, v in (result or {}).items() if k != "errors"}
                if result and result.get("errors"):
                    r.error_summary = redact("; ".join(result["errors"][:20]))
                r.finished_at = utcnow()
            return result
        except Exception as e:
            err = redact(f"{type(e).__name__}: {e}")[:500]
            log.warning("%s attempt %s failed: %s", task, attempt, err)
            with session_scope() as s:
                r = s.get(Run, run_id); r.status, r.error_summary, r.finished_at = "failed", err, utcnow()
                audit.record(s, "scheduler", f"{task}.failed", details={"attempt": attempt, "error": err}, outcome="error")
                if attempt == attempts or "Reconnect" in type(e).__name__:
                    notify(s, "run_failed", f"{task.replace('_', ' ').title()} failed",
                           err if "Reconnect" not in type(e).__name__ else "Gmail needs to be reconnected.",
                           f"fail:{task}:{datetime.now(settings.tz).date()}")
                    if "Reconnect" in type(e).__name__:
                        return None
            if attempt < attempts:
                time.sleep(delays[min(attempt - 1, len(delays) - 1)])
    return None


def discovery_job():
    from .pipeline.discovery import run_discovery
    from .sources.companies import probe_unresolved
    from .sources.registry import adapters

    def fn(s):
        ad = adapters()
        probe_unresolved(s, ad, limit=40)
        stats = run_discovery(s, ad)
        today = datetime.now(settings.tz).date()
        c = stats["daily_list"]
        dl = s.execute(select(DailyList).where(DailyList.list_date == today)).scalar_one()
        if notify(s, "daily_list", "Today's job list is ready",
                  f"{c['total']} jobs: {c['eligible']} state they sponsor, {c['needs_verification']} need verification.",
                  f"daily:{today}"):
            dl.notified_at = utcnow()
        return stats
    return run_task("discovery", fn)


def email_job():
    from .mail.gmail import GmailProvider
    from .mail.scan import scan
    p = GmailProvider()
    if not p.is_connected():
        return None
    return run_task("email_scan", lambda s: scan(s, p))


def digest_job():
    def fn(s):
        today = datetime.now(settings.tz).date()
        dl = s.execute(select(DailyList).where(DailyList.list_date == today)).scalar_one_or_none()
        review = s.scalar(select(func.count()).select_from(EmailMessage).where(EmailMessage.review_state == "needs_review"))
        ready = s.scalar(select(func.count()).select_from(Application).where(Application.status == "ready_for_review"))
        since = utcnow().replace(hour=0, minute=0, second=0)
        changed = s.scalar(select(func.count()).select_from(EmailMessage).where(EmailMessage.review_state == "applied",
                                                                                 EmailMessage.created_at >= since))
        failed = s.scalar(select(func.count()).select_from(Run).where(Run.status == "failed", Run.started_at >= since))
        body = (f"{(dl.counts or {}).get('total', 0) if dl else 0} new jobs today. {ready} applications ready for your review. "
                f"{changed} status changes from email, {review} emails to check." + (f" {failed} failed runs." if failed else ""))
        notify(s, "digest", "Daily job-search digest", body, f"digest:{today}")
        return {"sent": True}
    return run_task("digest", fn, attempts=1)


def recheck_job():
    """Re-verify tracked jobs are still listed; mark likely expired after misses.
    Discovery already refreshes last_verified_open_at for every listed job."""
    from .pipeline.discovery import mark_unseen_expired
    return run_task("recheck", lambda s: (mark_unseen_expired(s, days=6), {"ok": True})[1], attempts=1)


def start(discovery_hour: int | None = None) -> BackgroundScheduler:
    global _sched
    tz = settings.tz
    _sched = BackgroundScheduler(timezone=tz, job_defaults={"coalesce": True, "misfire_grace_time": 12 * 3600,
                                                            "max_instances": 1})
    _sched.add_job(discovery_job, CronTrigger(hour=discovery_hour if discovery_hour is not None else settings.discovery_hour,
                                              minute=0, timezone=tz), id="discovery", replace_existing=True)
    _sched.add_job(email_job, CronTrigger(hour=settings.email_scan_hour, minute=0, timezone=tz), id="email_scan",
                   replace_existing=True)
    _sched.add_job(digest_job, CronTrigger(hour=settings.digest_hour, minute=0, timezone=tz), id="digest",
                   replace_existing=True)
    _sched.add_job(recheck_job, CronTrigger(day="*/3", hour=5, timezone=tz), id="recheck", replace_existing=True)
    _sched.start()
    return _sched


def reschedule_discovery(hour: int) -> None:
    if _sched:
        _sched.reschedule_job("discovery", trigger=CronTrigger(hour=hour, minute=0, timezone=settings.tz))


def next_runs() -> dict:
    if not _sched:
        return {}
    return {j.id: j.next_run_time.isoformat() if j.next_run_time else None for j in _sched.get_jobs()}


def catch_up_on_start() -> None:
    """If the app was off at midnight, run the email scan once at startup."""
    with session_scope() as s:
        last = s.execute(select(Run).where(Run.task == "email_scan", Run.status == "ok")
                         .order_by(Run.started_at.desc())).scalars().first()
    now = datetime.now(settings.tz)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if last is None or (last.started_at.replace(tzinfo=last.started_at.tzinfo or utcnow().tzinfo) < midnight.astimezone(utcnow().tzinfo)):
        if _sched:
            _sched.add_job(email_job, id="email_catchup", replace_existing=True)
