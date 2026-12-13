"""Seed and probe employer boards."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..models import Company
from ..pipeline.normalize import normalize_company
from .base import SourceError
from .registry import detect_board, token_candidates

SEED = Path(__file__).with_name("seed_companies.json")


def upsert_company(s: Session, name: str, industry: str | None = None, ats_type: str | None = None,
                   token: str | None = None) -> Company:
    n = normalize_company(name)
    c = s.execute(select(Company).where(Company.normalized_name == n)).scalar_one_or_none()
    if c is None:
        c = Company(name=name, normalized_name=n, industry=industry)
        s.add(c)
    if ats_type and token:
        c.ats_type, c.ats_board_token, c.ats_status = ats_type, token, "unverified"
    s.flush()
    return c


def seed(s: Session) -> int:
    data = json.loads(SEED.read_text())
    for row in data["companies"]:
        upsert_company(s, row["name"], row.get("industry"))
    return len(data["companies"])


def probe_unresolved(s: Session, adapters: dict, limit: int = 200) -> dict:
    """For companies with no known board, try likely tokens on each ATS. Low-rate."""
    found, missing = 0, 0
    todo = s.execute(select(Company).where(Company.ats_type.is_(None), Company.ats_status == "unverified")).scalars().all()[:limit]
    for c in todo:
        hit = None
        for tok in token_candidates(c.name):
            for ats, ad in adapters.items():
                try:
                    if ad.probe(tok):
                        hit = (ats, tok); break
                except (SourceError, Exception):
                    continue
            if hit:
                break
        if hit:
            c.ats_type, c.ats_board_token, c.ats_status = hit[0], hit[1], "ok"; found += 1
        else:
            c.ats_status = "not_found"; missing += 1
    audit.record(s, "agent", "companies.probed", details={"found": found, "missing": missing})
    return {"found": found, "missing": missing}


def add_from_url(s: Session, company_name: str, url: str) -> Company | None:
    d = detect_board(url)
    if not d:
        return None
    return upsert_company(s, company_name, ats_type=d[0], token=d[1])
