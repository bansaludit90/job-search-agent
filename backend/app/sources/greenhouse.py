"""Greenhouse public Job Board API (no auth for reads).
https://developers.greenhouse.io/job-board.html"""
from __future__ import annotations

from datetime import datetime

from .base import PoliteClient, RawJob, SourceError, html_to_text

BASE = "https://boards-api.greenhouse.io/v1/boards"


class GreenhouseSource:
    name = "greenhouse"

    def __init__(self, client: PoliteClient):
        self.http = client

    def probe(self, token: str) -> bool:
        r = self.http.get(f"{BASE}/{token}")
        return r.status_code == 200

    def fetch_company(self, token: str, company_name: str) -> list[RawJob]:
        r = self.http.get(f"{BASE}/{token}/jobs", params={"content": "true"})
        if r.status_code == 404:
            raise SourceError("board not found")
        r.raise_for_status()
        out = []
        for j in r.json().get("jobs", []):
            posted = j.get("first_published") or j.get("updated_at")
            out.append(RawJob(
                source=self.name, external_id=str(j["id"]), company_name=company_name,
                title=j.get("title", "").strip(), location_raw=(j.get("location") or {}).get("name", ""),
                apply_url=j.get("absolute_url", ""), description_text=html_to_text(j.get("content")),
                posted_at=_d(posted), extra={"board_token": token},
            ))
        return out

    def questions(self, token: str, job_id: str) -> list[dict]:
        """Application form questions for one job, normalized to
        [{label, required, name, type, options}]."""
        r = self.http.get(f"{BASE}/{token}/jobs/{job_id}", params={"questions": "true"})
        r.raise_for_status()
        data = r.json()
        out = []
        for group in ("questions", "location_questions"):
            for q in data.get(group) or []:
                for f in q.get("fields") or []:
                    out.append({"label": q.get("label", ""), "required": bool(q.get("required")),
                                "name": f.get("name"), "type": f.get("type"),
                                "options": [v.get("label") for v in f.get("values") or []]})
        for block in data.get("compliance") or []:
            for q in block.get("questions") or []:
                for f in q.get("fields") or []:
                    out.append({"label": q.get("label", ""), "required": bool(q.get("required")),
                                "name": f.get("name"), "type": f.get("type"), "category_hint": "eeo",
                                "options": [v.get("label") for v in f.get("values") or []]})
        return out


def _d(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return None
