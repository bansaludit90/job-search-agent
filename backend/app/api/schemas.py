from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel


class FactIn(BaseModel):
    key: str
    value: str


class FactPatch(BaseModel):
    value: Optional[str] = None
    status: Optional[str] = None


class WorkAuthIn(BaseModel):
    auth_type: str
    needs_sponsorship_now: bool = False
    needs_sponsorship_later: bool = True
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    notes: Optional[str] = None


class PrefsIn(BaseModel):
    states: list[str] = []
    cities: list[str] = []
    remote_modes: list[str] = ["onsite", "hybrid", "remote"]
    min_salary: Optional[int] = None
    industries: list[str] = []
    company_sizes: list[str] = []
    role_keywords: list[str] = []
    graduation_date: Optional[date] = None
    include_ineligible: bool = False
    cover_letter_tone: str = "professional"
    cover_letter_length: str = "short"
    cover_letter_style_notes: Optional[str] = None
    discovery_hour: int = 6
    notifications_enabled: bool = True


class AnswerIn(BaseModel):
    question_text: str
    answer: str
    scope: str = "default"
    scope_value: Optional[str] = None
    category: Optional[str] = None


class CompanyIn(BaseModel):
    name: str
    url: Optional[str] = None
    ats_type: Optional[str] = None
    token: Optional[str] = None
    industry: Optional[str] = None
    domain: Optional[str] = None


class JobPatch(BaseModel):
    saved: Optional[bool] = None
    hidden: Optional[bool] = None
    eligibility_label: Optional[str] = None
    eligibility_note: Optional[str] = None


class AppIn(BaseModel):
    job_id: str
    force: bool = False


class AppPatch(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None
    recruiter_name: Optional[str] = None
    recruiter_email: Optional[str] = None
    follow_up_date: Optional[date] = None
    resume_document_id: Optional[str] = None
    ats_reference: Optional[str] = None
    applied_at: Optional[date] = None


class FieldEdit(BaseModel):
    index: int
    value: str


class CorrectionDecision(BaseModel):
    decision: str  # save_default|save_role_specific|save_company|one_time


class CoverLetterGen(BaseModel):
    tone: Optional[str] = None
    length: Optional[str] = None
    template_id: Optional[str] = None
    instructions: Optional[str] = None


class CoverLetterEdit(BaseModel):
    body: str
    accept_flagged: bool = False
    remember_style: Optional[str] = None


class Decision(BaseModel):
    approve: bool


class EmailResolve(BaseModel):
    action: str  # apply|dismiss
    application_id: Optional[str] = None
    status: Optional[str] = None


class SourceToggle(BaseModel):
    data_sources_enabled: dict


class SecretIn(BaseModel):
    value: str
