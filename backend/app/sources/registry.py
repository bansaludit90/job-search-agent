"""Source registry and helpers to detect an ATS board from a careers URL."""
from __future__ import annotations

import re

from .ashby import AshbySource
from .base import PoliteClient
from .greenhouse import GreenhouseSource
from .lever import LeverSource

_client: PoliteClient | None = None


def client() -> PoliteClient:
    global _client
    if _client is None:
        _client = PoliteClient()
    return _client


def adapters() -> dict:
    c = client()
    return {"greenhouse": GreenhouseSource(c), "lever": LeverSource(c), "ashby": AshbySource(c)}


URL_PATTERNS = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)")),
    ("lever", re.compile(r"jobs\.lever\.co/([\w.-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([\w.%-]+)")),
]


def detect_board(url: str) -> tuple[str, str] | None:
    for ats, pat in URL_PATTERNS:
        m = pat.search(url)
        if m:
            return ats, m.group(1)
    return None


def token_candidates(company_name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9 ]", "", company_name.lower()).strip()
    words = base.split()
    cands = ["".join(words), "-".join(words)]
    if words:
        cands.append(words[0])
    seen, out = set(), []
    for c in cands:
        if c and c not in seen:
            seen.add(c); out.append(c)
    return out
