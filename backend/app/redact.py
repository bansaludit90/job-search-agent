"""Scrub secrets and personal data before anything is logged or audited."""
from __future__ import annotations

import logging
import re

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
TOKEN = re.compile(r"\b(?:ya29\.[\w-]+|sk-ant-[\w-]+|1//[\w-]+|eyJ[\w-]+\.[\w-]+\.[\w-]+)")
SENSITIVE_KEYS = {"token", "access_token", "refresh_token", "password", "secret", "api_key",
                  "authorization", "gpa", "ssn", "dob", "answer", "value", "body", "email"}


def redact(text: str) -> str:
    text = TOKEN.sub("[token]", text)
    text = SSN.sub("[ssn]", text)
    text = EMAIL.sub("[email]", text)
    text = PHONE.sub("[phone]", text)
    return text


def redact_obj(o):
    if isinstance(o, dict):
        return {k: ("[redacted]" if k.lower() in SENSITIVE_KEYS else redact_obj(v)) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [redact_obj(v) for v in o]
    if isinstance(o, str):
        return redact(o)
    return o


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(str(record.msg))
        if record.args:
            record.args = tuple(redact(str(a)) for a in record.args) if isinstance(record.args, tuple) else record.args
        return True


def install_log_filter() -> None:
    root = logging.getLogger()
    for h in root.handlers or [logging.StreamHandler()]:
        h.addFilter(RedactingFilter())
    if not root.handlers:
        h = logging.StreamHandler(); h.addFilter(RedactingFilter()); root.addHandler(h)
    root.setLevel(logging.INFO)
