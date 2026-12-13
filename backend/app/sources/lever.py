"""Lever public Postings API (no auth for reads).
https://github.com/lever/postings-api"""
from __future__ import annotations

from datetime import datetime, timezone

from .base import PoliteClient, RawJob, SourceError

BASE = "https://api.lever.co/v0/postings"


class LeverSource:
    name = "lever"

    def __init__(self, client: PoliteClient):
        self.http = client

    def probe(self, token: str) -> bool:
        r = self.http.get(f"{BASE}/{token}", params={"mode": "json", "limit": 1})
        return r.status_code == 200 and isinstance(r.json(), list)

    def fetch_company(self, token: str, company_name: str) -> list[RawJob]:
        r = self.http.get(f"{BASE}/{token}", params={"mode": "json"})
        if r.status_code == 404:
            raise SourceError("board not found")
        r.raise_for_status()
        out = []
        for j in r.json():
            cats = j.get("categories") or {}
            desc = "\n\n".join(filter(None, [
                j.get("descriptionPlain"),
                *[f"{l.get('text','')}\n{_strip(l.get('content',''))}" for l in j.get("lists") or []],
                j.get("additionalPlain"),
            ]))
            sal = j.get("salaryRange") or {}
            wt = (j.get("workplaceType") or "").lower()
            out.append(RawJob(
                source=self.name, external_id=j["id"], company_name=company_name,
                title=j.get("text", "").strip(),
                location_raw=cats.get("location") or ", ".join(cats.get("allLocations") or []),
                apply_url=j.get("hostedUrl") or j.get("applyUrl", ""), description_text=desc,
                posted_at=datetime.fromtimestamp(j["createdAt"] / 1000, tz=timezone.utc).date() if j.get("createdAt") else None,
                comp_min=sal.get("min"), comp_max=sal.get("max"),
                comp_period={"per-year-salary": "year", "per-hour-wage": "hour"}.get(sal.get("interval")),
                remote_hint={"remote": "remote", "hybrid": "hybrid", "on-site": "onsite", "onsite": "onsite"}.get(wt),
                extra={"board_token": token, "commitment": cats.get("commitment")},
            ))
        return out


def _strip(s: str) -> str:
    from .base import html_to_text
    return html_to_text(s)
