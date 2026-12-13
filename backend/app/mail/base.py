"""Email provider interface. Implement for Outlook (Microsoft Graph) or IMAP later."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Protocol


@dataclass
class MailItem:
    provider: str
    message_id: str
    thread_id: str | None
    sender_name: str
    sender_email: str
    subject: str
    received_at: datetime
    body_text: str  # held in memory only; never persisted
    web_link: str | None = None


class MailProvider(Protocol):
    name: str

    def is_connected(self) -> bool: ...

    def list_since(self, since: datetime) -> Iterable[MailItem]: ...

    def disconnect(self) -> None: ...
