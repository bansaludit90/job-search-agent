"""Runtime settings. Everything is local; override with JOBAGENT_* env vars."""
from __future__ import annotations

import os
import platform
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo


def _default_home() -> Path:
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "JobAgent"
    return Path.home() / ".jobagent"


@dataclass
class Settings:
    home: Path = field(default_factory=lambda: Path(os.environ.get("JOBAGENT_HOME", _default_home())))
    timezone: str = os.environ.get("JOBAGENT_TZ", "America/Indiana/Indianapolis")
    host: str = "127.0.0.1"  # never bind publicly
    port: int = int(os.environ.get("JOBAGENT_PORT", "8765"))
    llm_provider: str = os.environ.get("JOBAGENT_LLM", "claude")  # claude | none
    llm_model: str = os.environ.get("JOBAGENT_LLM_MODEL", "claude-opus-5-5")
    discovery_hour: int = int(os.environ.get("JOBAGENT_DISCOVERY_HOUR", "6"))
    email_scan_hour: int = 0  # 12:00 AM local, per requirements
    digest_hour: int = 7
    daily_target: int = 50
    approval_ttl_minutes: int = 15
    user_agent: str = "PersonalJobSearchAgent/0.1 (personal, low-rate; respects robots.txt)"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def db_path(self) -> Path:
        return self.home / "jobagent.db"

    @property
    def docs_dir(self) -> Path:
        return self.home / "documents"

    def ensure_dirs(self) -> None:
        for p in (self.home, self.docs_dir):
            p.mkdir(parents=True, exist_ok=True)
            os.chmod(p, 0o700)


settings = Settings()
