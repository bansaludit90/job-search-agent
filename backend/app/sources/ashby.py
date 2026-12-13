"""Ashby public Job Posting API (no auth for reads).
https://developers.ashbyhq.com/docs/public-job-posting-api"""
from __future__ import annotations

from datetime import datetime

from .base import PoliteClient, RawJob, SourceError, html_to_text

BASE = "https://api.ashbyhq.com/posting-api/job-board"


class AshbySource:
    name = "ashby"

    def __init__(self, client: PoliteClient):
        self.http = client

    def probe(self, token: str) -> bool:
        r = self.http.get(f"{BASE}/{token}")
        return r.status_code == 200 and "jobs" in r.json()

    def fetch_company(self, token: str, company_name: str) -> list[RawJob]:
        r = self.http.get(f"{BASE}/{token}", params={"includeCompensation": "true"})
        if r.status_code == 404:
            raise SourceError("board not found")
        r.raise_for_status()
        out = []
        for j in r.json().get("jobs", []):
            if j.get("isListed") is False:
                continue
            locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
            wt = (j.get("workplaceType") or "").lower()
            out.append(RawJob(
                source=self.name, external_id=j["id"], company_name=company_name,
                title=j.get("title", "").strip(), location_raw="; ".join(filter(None, locs)),
                apply_url=j.get("applyUrl") or j.get("jobUrl", ""),
                description_text=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                posted_at=_d(j.get("publishedAt")),
                remote_hint="remote" if j.get("isRemote") or wt == "remote" else {"hybrid": "hybrid", "onsite": "onsite"}.get(wt),
                extra={"board_token": token, "compensation": (j.get("compensation") or {}).get("compensationTierSummary")},
            ))
        return out


def _d(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return None
