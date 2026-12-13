"""Daily discovery: fetch every enabled company board, normalize, dedupe, classify,
flag, score, and build today's list."""
from __future__ import annotations

import difflib
import logging
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import settings
from ..models import (Company, DailyList, Job, JobEligibility, JobFlag, JobScore, JobSighting,
                      Preferences, utcnow)
from ..sources.base import RawJob, SourceError
from . import eligibility, flags, normalize, scoring
from .profile_view import profile_summary

log = logging.getLogger(__name__)

TARGET_FAMILIES = {f for f, _ in normalize.ROLE_FAMILIES}


def dedupe_key(company: str, title: str, state: str | None, city: str | None) -> str:
    return "|".join([normalize.normalize_company(company), normalize.normalize_title(title),
                     (state or "").upper(), (city or "").lower()])


def is_relevant(raw: RawJob, loc: dict, family: str | None) -> bool:
    return bool(family) and normalize.TARGET_TITLE.search(raw.title) is not None


def find_duplicate(s: Session, company_id: str, key: str, title_norm: str, desc: str) -> Job | None:
    j = s.execute(select(Job).where(Job.dedupe_key == key)).scalars().first()
    if j:
        return j
    # Same company, near-identical title and description: treat as duplicate.
    for cand in s.execute(select(Job).where(Job.company_id == company_id)).scalars():
        if difflib.SequenceMatcher(None, cand.normalized_title, title_norm).ratio() > 0.92:
            a, b = (cand.description_text or "")[:2000], (desc or "")[:2000]
            if a and b and difflib.SequenceMatcher(None, a, b).quick_ratio() > 0.9:
                return cand
    return None


def ingest(s: Session, raw: RawJob, company: Company, prefs: dict, profile: dict,
           use_llm: bool = True) -> tuple[Job | None, bool]:
    """Insert or refresh one listing. Returns (job, created)."""
    loc = normalize.parse_location(raw.location_raw, raw.remote_hint)
    family = normalize.role_family(raw.title, raw.description_text)
    if not is_relevant(raw, loc, family):
        return None, False
    title_norm = normalize.normalize_title(raw.title)
    key = dedupe_key(company.name, raw.title, loc["state"], loc["city"])
    now = utcnow()
    job = find_duplicate(s, company.id, key, title_norm, raw.description_text)
    created = job is None
    if created:
        job = Job(company_id=company.id, title=raw.title, normalized_title=title_norm, dedupe_key=key,
                  apply_url=raw.apply_url, is_direct_link=raw.is_direct_link, first_seen_at=now)
        s.add(job)
    elif raw.is_direct_link and not job.is_direct_link:
        job.apply_url, job.is_direct_link = raw.apply_url, True  # prefer direct employer links
    job.city, job.state, job.is_us = loc["city"], loc["state"], loc["is_us"]
    job.remote_mode, job.location_raw = loc["remote_mode"], raw.location_raw
    job.posted_at = raw.posted_at or job.posted_at
    job.comp_min, job.comp_max, job.comp_period = raw.comp_min, raw.comp_max, raw.comp_period
    job.description_text = raw.description_text
    job.role_family = family
    job.seniority = normalize.seniority(raw.title, raw.description_text)
    job.requirements_summary = summarize_requirements(raw.description_text)
    job.last_verified_open_at, job.status = now, "open"
    s.flush()

    if not s.execute(select(JobSighting).where(JobSighting.job_id == job.id, JobSighting.source_name == raw.source,
                                               JobSighting.source_url == raw.apply_url)).scalar_one_or_none():
        s.add(JobSighting(job_id=job.id, source_name=raw.source, source_url=raw.apply_url, external_id=raw.external_id))

    el = s.execute(select(JobEligibility).where(JobEligibility.job_id == job.id)).scalar_one_or_none()
    if el is None or el.method != "manual":
        res = eligibility.classify(raw.description_text, use_llm=use_llm and created)
        if el is None:
            el = JobEligibility(job_id=job.id, label=res.label, method=res.method)
            s.add(el)
        if created or el.label == "needs_verification" or res.method == "rule":
            el.label, el.evidence_quote, el.method = res.label, res.quote, res.method
        el.evidence_url, el.checked_at = raw.apply_url, now

    s.query(JobFlag).filter(JobFlag.job_id == job.id, JobFlag.flag != "duplicate").delete()
    for f, reason in flags.flags_for(raw.title, raw.description_text, job.seniority, job.posted_at, job.is_us,
                                     job.deadline):
        s.add(JobFlag(job_id=job.id, flag=f, reason=reason))

    sc, why = scoring.score({**job_dict(job), "eligibility": el.label}, profile, prefs)
    js = s.execute(select(JobScore).where(JobScore.job_id == job.id)).scalar_one_or_none()
    if js is None:
        s.add(JobScore(job_id=job.id, fit_score=sc, rationale=why))
    else:
        js.fit_score, js.rationale, js.scored_at = sc, why, now
    return job, created


def summarize_requirements(desc: str) -> str:
    import re
    lines = [l.strip(" -•*\t") for l in (desc or "").splitlines()]
    keep = [l for l in lines if 20 < len(l) < 220 and re.search(
        r"degree|bachelor|gpa|experience|excel|financial model|sql|python|cpa|cfa|valuation|accounting|communication|years", l, re.I)]
    return "\n".join(keep[:6])


def job_dict(j: Job) -> dict:
    return {c.name: getattr(j, c.name) for c in Job.__table__.columns}


def prefs_dict(s: Session) -> dict:
    p = s.execute(select(Preferences)).scalars().first()
    if not p:
        return {}
    return {"states": p.states, "remote_modes": p.remote_modes, "min_salary": p.min_salary,
            "include_ineligible": p.include_ineligible}


def run_discovery(s: Session, adapters: dict, use_llm: bool = True, today: date | None = None) -> dict:
    today = today or datetime.now(settings.tz).date()
    prefs, profile = prefs_dict(s), profile_summary(s)
    stats = {"companies": 0, "boards_ok": 0, "boards_failed": 0, "seen": 0, "new": 0, "errors": []}
    companies = s.execute(select(Company).where(Company.ats_type.is_not(None),
                                                Company.ats_status.in_(["ok", "unverified"]))).scalars().all()
    for c in companies:
        stats["companies"] += 1
        ad = adapters.get(c.ats_type)
        if not ad:
            continue
        try:
            raws = ad.fetch_company(c.ats_board_token, c.name)
            c.ats_status = "ok"
            stats["boards_ok"] += 1
        except SourceError as e:
            c.ats_status = "not_found" if "not found" in str(e) else "error"
            stats["boards_failed"] += 1
            stats["errors"].append(f"{c.name}: {e}")
            continue
        except Exception as e:  # keep going; one board never stops the run
            c.ats_status = "error"; stats["boards_failed"] += 1
            stats["errors"].append(f"{c.name}: {type(e).__name__}")
            continue
        for raw in raws:
            job, created = ingest(s, raw, c, prefs, profile, use_llm=use_llm)
            if job:
                stats["seen"] += 1
                stats["new"] += int(created)
        s.flush()
    mark_unseen_expired(s)
    dl = build_daily_list(s, today, prefs)
    stats["daily_list"] = dl.counts
    audit.record(s, "scheduler", "discovery.completed", "daily_list", str(today),
                 {k: v for k, v in stats.items() if k != "errors"} | {"error_count": len(stats["errors"])})
    return stats


def mark_unseen_expired(s: Session, days: int = 3) -> None:
    from datetime import timedelta
    cutoff = utcnow() - timedelta(days=days)
    for j in s.execute(select(Job).where(Job.status == "open")).scalars():
        lv = j.last_verified_open_at
        if lv and (lv.replace(tzinfo=cutoff.tzinfo) if lv.tzinfo is None else lv) < cutoff:
            j.status = "likely_expired"


def build_daily_list(s: Session, today: date, prefs: dict) -> DailyList:
    """Top U.S. entry-level jobs, eligible first, then needs-verification.
    Ineligible and flagged-senior/not-US jobs are excluded unless the user opts in."""
    rows = []
    for j in s.execute(select(Job).where(Job.status == "open", Job.hidden.is_(False))).scalars():
        el = s.execute(select(JobEligibility).where(JobEligibility.job_id == j.id)).scalar_one_or_none()
        fl = {f.flag for f in s.execute(select(JobFlag).where(JobFlag.job_id == j.id)).scalars()}
        sc = s.execute(select(JobScore).where(JobScore.job_id == j.id)).scalar_one_or_none()
        label = el.label if el else "needs_verification"
        if not j.is_us or fl & {"not_us", "suspicious", "commission_only", "expired", "senior"}:
            continue
        if j.seniority == "intern":
            continue
        if label == "ineligible" and not prefs.get("include_ineligible"):
            continue
        rank = {"eligible": 0, "needs_verification": 1, "ineligible": 2}[label]
        rows.append((rank, -(sc.fit_score if sc else 0), j.id, label))
    rows.sort()
    picked = rows[: max(settings.daily_target, 50) * 2]  # show the full verified pool, target 50
    counts = {"total": len(picked), "eligible": sum(r[3] == "eligible" for r in picked),
              "needs_verification": sum(r[3] == "needs_verification" for r in picked),
              "target": settings.daily_target, "met_target": len(picked) >= settings.daily_target}
    dl = s.execute(select(DailyList).where(DailyList.list_date == today)).scalar_one_or_none()
    if dl is None:
        dl = DailyList(list_date=today); s.add(dl)
    dl.job_ids, dl.counts = [r[2] for r in picked], counts
    return dl
