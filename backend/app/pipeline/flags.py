"""Flags for listings that need caution."""
from __future__ import annotations

import re
from datetime import date, timedelta

COMMISSION = re.compile(r"commission[- ]only|100% commission|unlimited earning potential|1099 (?:contractor|position)", re.I)
SUSPICIOUS = re.compile(r"(?:pay|purchase).{0,40}(?:training|equipment|starter kit)|wire transfer|check cashing|crypto(?:currency)? payment|telegram|whatsapp (?:us|interview)|no experience.{0,20}\$\d{3,}\s*/\s*(?:day|week)", re.I)


def flags_for(title: str, desc: str, seniority: str, posted_at: date | None, is_us: bool,
              deadline: date | None = None, today: date | None = None) -> list[tuple[str, str]]:
    today = today or date.today()
    out = []
    if seniority in ("senior", "mid"):
        out.append(("senior", f"Looks {seniority}-level based on title or years of experience"))
    if COMMISSION.search(desc or ""):
        out.append(("commission_only", "Mentions commission-only or contractor pay"))
    if SUSPICIOUS.search(desc or ""):
        out.append(("suspicious", "Contains patterns common in job scams"))
    if posted_at and posted_at < today - timedelta(days=60):
        out.append(("expired", f"Posted {posted_at.isoformat()}, over 60 days ago"))
    if deadline and deadline < today:
        out.append(("expired", f"Deadline {deadline.isoformat()} has passed"))
    if not is_us:
        out.append(("not_us", "Location is not clearly in the United States"))
    return out
