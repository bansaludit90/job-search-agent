"""Read-only view of the confirmed profile used by scoring, prefill and cover letters.
Only facts with status 'confirmed' are ever used."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ProfileFact


def confirmed_facts(s: Session) -> list[ProfileFact]:
    return list(s.execute(select(ProfileFact).where(ProfileFact.status == "confirmed")).scalars())


def facts_by_key(s: Session) -> dict[str, str]:
    return {f.key: f.value for f in confirmed_facts(s)}


def profile_summary(s: Session) -> dict:
    fk = facts_by_key(s)
    skills = []
    for k, v in fk.items():
        if k.startswith("skills"):
            skills += [x.strip() for x in v.split(",") if x.strip()]
    majors = [v for k, v in fk.items() if k.startswith("education") and k.endswith(".major")]
    return {"skills": skills, "majors": majors, "facts": fk}
