"""ORM models. Mirrors the schema in the design proposal."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .crypto import Encrypted
from .db import Base


def _id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TS:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ---------- Profile and documents ----------

class Document(TS, Base):
    __tablename__ = "documents"
    kind: Mapped[str] = mapped_column(String(32))  # resume|cover_template|transcript|linkedin_export|auth_doc|other
    filename: Mapped[str] = mapped_column(String(255))
    label: Mapped[str | None] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    stored_path: Mapped[str] = mapped_column(Encrypted(1024))
    text_content: Mapped[str | None] = mapped_column(Encrypted(None))
    is_approved_for_upload: Mapped[bool] = mapped_column(Boolean, default=False)


SENSITIVE_FACT_PREFIXES = ("education.gpa", "authorization.", "contact.", "eeo.", "personal.")


class ProfileFact(TS, Base):
    __tablename__ = "profile_facts"
    key: Mapped[str] = mapped_column(String(128), index=True)
    value: Mapped[str] = mapped_column(Encrypted(None))
    status: Mapped[str] = mapped_column(String(24), default="needs_confirmation")  # confirmed|needs_confirmation|conflicting|rejected
    source: Mapped[str] = mapped_column(String(64), default="user")  # user|extraction|email
    source_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    source_excerpt: Mapped[str | None] = mapped_column(Encrypted(None))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProfileFactHistory(TS, Base):
    __tablename__ = "profile_fact_history"
    fact_id: Mapped[str] = mapped_column(ForeignKey("profile_facts.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(128))
    old_value: Mapped[str | None] = mapped_column(Encrypted(None))
    new_value: Mapped[str | None] = mapped_column(Encrypted(None))
    old_status: Mapped[str | None] = mapped_column(String(24))
    new_status: Mapped[str | None] = mapped_column(String(24))
    changed_by: Mapped[str] = mapped_column(String(24))
    source: Mapped[str | None] = mapped_column(String(255))


class WorkAuthorization(TS, Base):
    __tablename__ = "work_authorization"
    auth_type: Mapped[str] = mapped_column(Encrypted(64))  # CPT|OPT|STEM_OPT|H1B|citizen_or_pr|other
    needs_sponsorship_now: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_sponsorship_later: Mapped[bool] = mapped_column(Boolean, default=True)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Encrypted(None))


class Preferences(TS, Base):
    __tablename__ = "preferences"
    states: Mapped[list] = mapped_column(JSON, default=list)
    cities: Mapped[list] = mapped_column(JSON, default=list)
    remote_modes: Mapped[list] = mapped_column(JSON, default=lambda: ["onsite", "hybrid", "remote"])
    min_salary: Mapped[int | None] = mapped_column(Integer)
    industries: Mapped[list] = mapped_column(JSON, default=list)
    company_sizes: Mapped[list] = mapped_column(JSON, default=list)
    role_keywords: Mapped[list] = mapped_column(JSON, default=list)
    graduation_date: Mapped[date | None] = mapped_column(Date)
    include_ineligible: Mapped[bool] = mapped_column(Boolean, default=False)
    cover_letter_tone: Mapped[str] = mapped_column(String(32), default="professional")
    cover_letter_length: Mapped[str] = mapped_column(String(16), default="short")  # short|medium
    cover_letter_style_notes: Mapped[str | None] = mapped_column(Text)
    discovery_hour: Mapped[int] = mapped_column(Integer, default=6)
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------- Answer library ----------

class Answer(TS, Base):
    __tablename__ = "answers"
    question_text: Mapped[str] = mapped_column(Text)
    question_category: Mapped[str] = mapped_column(String(48))
    normalized_key: Mapped[str] = mapped_column(String(255), index=True)
    answer: Mapped[str] = mapped_column(Encrypted(None))
    scope: Mapped[str] = mapped_column(String(16), default="default")  # default|role_type|company|one_time
    scope_value: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AnswerUsage(TS, Base):
    __tablename__ = "answer_usage"
    answer_id: Mapped[str | None] = mapped_column(ForeignKey("answers.id", ondelete="SET NULL"))
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    field_label: Mapped[str] = mapped_column(String(255))
    value_hash: Mapped[str] = mapped_column(String(64))
    was_edited_by_user: Mapped[bool] = mapped_column(Boolean, default=False)


class FieldCorrection(TS, Base):
    __tablename__ = "field_corrections"
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    field_label: Mapped[str] = mapped_column(String(255))
    proposed_value: Mapped[str | None] = mapped_column(Encrypted(None))
    user_value: Mapped[str | None] = mapped_column(Encrypted(None))
    decision: Mapped[str] = mapped_column(String(24), default="pending")  # save_default|save_role_specific|one_time|pending


# ---------- Jobs ----------

class Company(TS, Base):
    __tablename__ = "companies"
    name: Mapped[str] = mapped_column(String(255))
    normalized_name: Mapped[str] = mapped_column(String(255), unique=True)
    domain: Mapped[str | None] = mapped_column(String(255))
    ats_type: Mapped[str | None] = mapped_column(String(32))
    ats_board_token: Mapped[str | None] = mapped_column(String(128))
    ats_status: Mapped[str] = mapped_column(String(24), default="unverified")  # unverified|ok|not_found|error
    industry: Mapped[str | None] = mapped_column(String(64))
    size_band: Mapped[str | None] = mapped_column(String(32))
    sponsorship_history_note: Mapped[str | None] = mapped_column(Text)
    sponsorship_history_source: Mapped[str | None] = mapped_column(String(512))


class JobSource(TS, Base):
    __tablename__ = "job_sources"
    name: Mapped[str] = mapped_column(String(64), unique=True)
    adapter: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, default=30)
    terms_note: Mapped[str | None] = mapped_column(Text)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(255))


class Job(TS, Base):
    __tablename__ = "jobs"
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    company: Mapped[Company] = relationship(lazy="joined")
    title: Mapped[str] = mapped_column(String(512))
    normalized_title: Mapped[str] = mapped_column(String(512))
    seniority: Mapped[str] = mapped_column(String(24), default="unknown")  # entry|mid|senior|intern|unknown
    city: Mapped[str | None] = mapped_column(String(128))
    state: Mapped[str | None] = mapped_column(String(8))
    location_raw: Mapped[str | None] = mapped_column(String(512))
    remote_mode: Mapped[str] = mapped_column(String(16), default="unknown")  # onsite|hybrid|remote|unknown
    is_us: Mapped[bool] = mapped_column(Boolean, default=True)
    apply_url: Mapped[str] = mapped_column(String(2048))
    is_direct_link: Mapped[bool] = mapped_column(Boolean, default=True)
    posted_at: Mapped[date | None] = mapped_column(Date)
    deadline: Mapped[date | None] = mapped_column(Date)
    comp_min: Mapped[float | None] = mapped_column(Float)
    comp_max: Mapped[float | None] = mapped_column(Float)
    comp_period: Mapped[str | None] = mapped_column(String(16))
    description_text: Mapped[str | None] = mapped_column(Text)
    requirements_summary: Mapped[str | None] = mapped_column(Text)
    role_family: Mapped[str | None] = mapped_column(String(48))
    dedupe_key: Mapped[str] = mapped_column(String(512), index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_verified_open_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|likely_expired|closed
    saved: Mapped[bool] = mapped_column(Boolean, default=False)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)


class JobSighting(TS, Base):
    __tablename__ = "job_sightings"
    __table_args__ = (UniqueConstraint("job_id", "source_name", "source_url"),)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    source_name: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str] = mapped_column(String(2048))
    external_id: Mapped[str | None] = mapped_column(String(255))
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class JobEligibility(TS, Base):
    __tablename__ = "job_eligibility"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), unique=True)
    label: Mapped[str] = mapped_column(String(24))  # eligible|ineligible|needs_verification
    evidence_quote: Mapped[str | None] = mapped_column(Text)
    evidence_url: Mapped[str | None] = mapped_column(String(2048))
    method: Mapped[str] = mapped_column(String(16))  # rule|llm|manual
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class JobFlag(TS, Base):
    __tablename__ = "job_flags"
    __table_args__ = (UniqueConstraint("job_id", "flag"),)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    flag: Mapped[str] = mapped_column(String(32))  # expired|suspicious|commission_only|senior|duplicate|not_us
    reason: Mapped[str] = mapped_column(Text)


class JobScore(TS, Base):
    __tablename__ = "job_scores"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), unique=True)
    fit_score: Mapped[int] = mapped_column(Integer)
    rationale: Mapped[str] = mapped_column(Text)
    profile_version: Mapped[str | None] = mapped_column(String(64))
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DailyList(TS, Base):
    __tablename__ = "daily_lists"
    list_date: Mapped[date] = mapped_column(Date, unique=True)
    job_ids: Mapped[list] = mapped_column(JSON, default=list)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- Applications and email ----------

APPLICATION_STATUSES = [
    "interested", "preparing", "ready_for_review", "submitted", "assessment_requested",
    "interviewing", "offer", "rejected", "withdrawn", "closed_no_response",
]


class Application(TS, Base):
    __tablename__ = "applications"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    job: Mapped[Job] = relationship(lazy="joined")
    status: Mapped[str] = mapped_column(String(32), default="interested")
    recruiter_name: Mapped[str | None] = mapped_column(String(255))
    recruiter_email: Mapped[str | None] = mapped_column(Encrypted(512))
    applied_at: Mapped[date | None] = mapped_column(Date)
    resume_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    cover_letter_id: Mapped[str | None] = mapped_column(String(36))
    follow_up_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Encrypted(None))
    ats_reference: Mapped[str | None] = mapped_column(String(255))


class ApplicationStatusHistory(TS, Base):
    __tablename__ = "application_status_history"
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(Text)
    evidence_email_id: Mapped[str | None] = mapped_column(String(36))
    changed_by: Mapped[str] = mapped_column(String(24))


class CoverLetter(TS, Base):
    __tablename__ = "cover_letters"
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    template_id: Mapped[str | None] = mapped_column(String(36))
    tone: Mapped[str] = mapped_column(String(32))
    length: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(Encrypted(None))
    version: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(String(16), default="draft")  # draft|approved
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    facts_used: Mapped[list] = mapped_column(JSON, default=list)
    unsupported_sentences: Mapped[list] = mapped_column(JSON, default=list)


class EmailMessage(TS, Base):
    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("provider", "provider_message_id"),)
    provider: Mapped[str] = mapped_column(String(16))
    provider_message_id: Mapped[str] = mapped_column(String(255))
    thread_id: Mapped[str | None] = mapped_column(String(255))
    sender_domain: Mapped[str | None] = mapped_column(String(255))
    sender_name: Mapped[str | None] = mapped_column(String(255))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    subject_hash: Mapped[str | None] = mapped_column(String(64))
    summary: Mapped[str | None] = mapped_column(Encrypted(None))
    classification: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_sentence: Mapped[str | None] = mapped_column(Encrypted(None))
    matched_application_id: Mapped[str | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"))
    review_state: Mapped[str] = mapped_column(String(16), default="none")  # none|needs_review|applied|dismissed
    proposed_status: Mapped[str | None] = mapped_column(String(32))


# ---------- Control and audit ----------

class Connection(TS, Base):
    __tablename__ = "connections"
    provider: Mapped[str] = mapped_column(String(32))
    account_label: Mapped[str] = mapped_column(String(255))
    scopes_granted: Mapped[list] = mapped_column(JSON, default=list)
    data_sources_enabled: Mapped[dict] = mapped_column(JSON, default=dict)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_ref: Mapped[str | None] = mapped_column(String(128))  # keychain entry name, never the token


class Approval(TS, Base):
    __tablename__ = "approvals"
    action_type: Mapped[str] = mapped_column(String(32))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text)
    payload_hash: Mapped[str] = mapped_column(String(64))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision: Mapped[str] = mapped_column(String(16), default="pending")  # pending|approved|denied|consumed|expired
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_log"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor: Mapped[str] = mapped_column(String(16))  # user|agent|scheduler
    action: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    approval_id: Mapped[str | None] = mapped_column(String(36))
    outcome: Mapped[str] = mapped_column(String(16), default="ok")
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class Run(TS, Base):
    __tablename__ = "runs"
    task: Mapped[str] = mapped_column(String(32))
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="running")  # running|ok|partial|failed
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    error_summary: Mapped[str | None] = mapped_column(Text)


class Notification(TS, Base):
    __tablename__ = "notifications"
    kind: Mapped[str] = mapped_column(String(32))  # daily_list|digest|run_failed|reconnect
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(String(128), unique=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class PrefillPacket(TS, Base):
    """Prepared application: form questions matched to profile facts and saved answers.
    Built automatically when a job enters the to-do list. Values are encrypted."""
    __tablename__ = "prefill_packets"
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), unique=True)
    form_source: Mapped[str] = mapped_column(String(32))  # greenhouse_api|lever_api|ashby_api|standard_fields
    fields_json: Mapped[str] = mapped_column(Encrypted(None))  # JSON list of field dicts
    unknown_count: Mapped[int] = mapped_column(Integer, default=0)
    filled_count: Mapped[int] = mapped_column(Integer, default=0)
    prepared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
