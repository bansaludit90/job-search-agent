"""Notifications: stored in the dashboard and shown as a macOS notification.
De-duplicated by key so the same alert never fires twice."""
from __future__ import annotations

import platform
import subprocess

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Notification, Preferences


def notify(s: Session, kind: str, title: str, body: str, dedupe_key: str) -> bool:
    if s.execute(select(Notification).where(Notification.dedupe_key == dedupe_key)).scalar_one_or_none():
        return False
    s.add(Notification(kind=kind, title=title, body=body, dedupe_key=dedupe_key))
    prefs = s.execute(select(Preferences)).scalars().first()
    if (prefs is None or prefs.notifications_enabled) and platform.system() == "Darwin":
        t = title.replace('"', "'"); b = body.replace('"', "'")[:200]
        try:
            subprocess.run(["osascript", "-e", f'display notification "{b}" with title "{t}"'],
                           timeout=5, check=False, capture_output=True)
        except Exception:
            pass
    return True
