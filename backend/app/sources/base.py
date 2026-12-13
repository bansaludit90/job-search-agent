"""Job source interface plus a polite HTTP client shared by all adapters."""
from __future__ import annotations

import html
import re
import threading
import time
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol
from urllib.parse import urlparse

import httpx

from ..config import settings


@dataclass
class RawJob:
    source: str
    external_id: str
    company_name: str
    title: str
    location_raw: str
    apply_url: str
    description_text: str = ""
    posted_at: date | None = None
    comp_min: float | None = None
    comp_max: float | None = None
    comp_period: str | None = None
    remote_hint: str | None = None  # onsite|hybrid|remote
    is_direct_link: bool = True
    extra: dict = field(default_factory=dict)


class JobSourceAdapter(Protocol):
    name: str

    def fetch_company(self, token: str, company_name: str) -> list[RawJob]: ...

    def probe(self, token: str) -> bool: ...


class SourceError(Exception):
    pass


class PoliteClient:
    """Rate-limited, robots-aware GET client. One request per `min_interval` per host."""

    def __init__(self, min_interval: float = 1.0, timeout: float = 20.0):
        self.min_interval = min_interval
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._lock = threading.Lock()
        self.client = httpx.Client(timeout=timeout, headers={"User-Agent": settings.user_agent},
                                   follow_redirects=True)

    def _wait(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            delta = now - self._last.get(host, 0)
            if delta < self.min_interval:
                time.sleep(self.min_interval - delta)
            self._last[host] = time.monotonic()

    def allowed(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.client.get(base + "/robots.txt")
                if r.status_code >= 400:
                    self._robots[base] = None  # no robots.txt: allowed
                else:
                    rp.parse(r.text.splitlines()); self._robots[base] = rp
            except httpx.HTTPError:
                self._robots[base] = None
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch(settings.user_agent, url)

    def get(self, url: str, params: dict | None = None, check_robots: bool = False) -> httpx.Response:
        if check_robots and not self.allowed(url):
            raise SourceError(f"robots.txt disallows {urlparse(url).netloc}{urlparse(url).path}")
        self._wait(urlparse(url).netloc)
        for attempt in range(3):
            try:
                r = self.client.get(url, params=params)
            except httpx.HTTPError as e:
                if attempt == 2:
                    raise SourceError(f"network error: {type(e).__name__}") from e
                time.sleep(2 ** attempt); continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(float(r.headers.get("retry-after", 2 ** (attempt + 1))))
                continue
            return r
        raise SourceError(f"gave up after retries: {url}")


_TAG = re.compile(r"<[^>]+>")


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)  # Greenhouse double-escapes
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", "\n", s)
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()
