"""Fit score 0-100 from confirmed profile facts and preferences, with a plain rationale.
Deterministic so it is explainable; the LLM is not used for ranking."""
from __future__ import annotations

import re

FAMILY_WEIGHT = {
    "investment_banking": 1.0, "consulting": 1.0, "corporate_finance": 1.0, "valuation": 0.95,
    "risk": 0.9, "asset_management": 0.9, "operations": 0.85, "audit": 0.85, "tax": 0.8,
    "data_analytics": 0.8,
}


def score(job: dict, profile: dict, prefs: dict) -> tuple[int, str]:
    pts, why = 0, []
    fam = job.get("role_family")
    if fam:
        w = FAMILY_WEIGHT.get(fam, 0.6)
        pts += int(30 * w); why.append(f"{fam.replace('_', ' ')} role")
    else:
        why.append("role type unclear")

    if job.get("seniority") == "entry":
        pts += 20; why.append("entry level")
    elif job.get("seniority") == "unknown":
        pts += 10

    elig = job.get("eligibility")
    if elig == "eligible":
        pts += 25; why.append("states it sponsors or accepts OPT")
    elif elig == "needs_verification":
        pts += 8; why.append("sponsorship not stated")

    skills = [s.lower() for s in profile.get("skills", [])]
    desc = (job.get("description_text") or "").lower()
    hits = [s for s in skills if len(s) > 2 and re.search(rf"\b{re.escape(s)}\b", desc)]
    if hits:
        pts += min(15, 3 * len(hits)); why.append("matches your skills: " + ", ".join(hits[:4]))

    majors = [m.lower() for m in profile.get("majors", [])]
    if any(m.split()[0] in desc for m in majors if m):
        pts += 5; why.append("asks for your field of study")

    states = prefs.get("states") or []
    if states and job.get("state") in states:
        pts += 5; why.append(f"in {job.get('state')}")
    if job.get("remote_mode") in (prefs.get("remote_modes") or []):
        pts += 0
    elif prefs.get("remote_modes") and job.get("remote_mode") not in ("unknown", None):
        pts -= 10; why.append(f"{job.get('remote_mode')} is outside your preference")

    if prefs.get("min_salary") and job.get("comp_max") and job.get("comp_period") == "year":
        if job["comp_max"] < prefs["min_salary"]:
            pts -= 10; why.append("pay below your minimum")
        else:
            pts += 3; why.append("pay meets your minimum")

    return max(0, min(100, pts)), "; ".join(why).capitalize() + "."
