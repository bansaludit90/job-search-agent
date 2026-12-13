"""Key management and field-level encryption.

Keys live in the OS keychain (macOS Keychain via `keyring`). For tests or headless
use, JOBAGENT_KEY_FILE_FALLBACK=1 stores keys in a 0600 file under the app home.
"""
from __future__ import annotations

import json
import os
import secrets

import keyring
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.types import String, TypeDecorator

from .config import settings

SERVICE = "job-search-agent"


def _fallback_path():
    return settings.home / ".keys.json"


def _use_fallback() -> bool:
    return os.environ.get("JOBAGENT_KEY_FILE_FALLBACK") == "1"


def _fallback_load() -> dict:
    p = _fallback_path()
    return json.loads(p.read_text()) if p.exists() else {}


def _fallback_save(d: dict) -> None:
    settings.ensure_dirs()
    p = _fallback_path()
    p.write_text(json.dumps(d))
    os.chmod(p, 0o600)


def set_secret(name: str, value: str) -> None:
    if _use_fallback():
        d = _fallback_load(); d[name] = value; _fallback_save(d); return
    keyring.set_password(SERVICE, name, value)


def get_secret(name: str) -> str | None:
    if _use_fallback():
        return _fallback_load().get(name)
    return keyring.get_password(SERVICE, name)


def delete_secret(name: str) -> None:
    if _use_fallback():
        d = _fallback_load(); d.pop(name, None); _fallback_save(d); return
    try:
        keyring.delete_password(SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass


def _get_or_create(name: str, factory) -> str:
    v = get_secret(name)
    if not v:
        v = factory()
        set_secret(name, v)
    return v


def field_key() -> bytes:
    return _get_or_create("field-key", lambda: Fernet.generate_key().decode()).encode()


def db_key() -> str:
    return _get_or_create("db-key", lambda: secrets.token_hex(32))


_fernet: Fernet | None = None


def fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(field_key())
    return _fernet


def reset_cache() -> None:
    global _fernet
    _fernet = None


def encrypt_str(s: str | None) -> str | None:
    if s is None:
        return None
    return fernet().encrypt(s.encode()).decode()


def decrypt_str(s: str | None) -> str | None:
    if s is None:
        return None
    try:
        return fernet().decrypt(s.encode()).decode()
    except InvalidToken:
        raise ValueError("Could not decrypt field: wrong key or corrupted data")


def encrypt_bytes(b: bytes) -> bytes:
    return fernet().encrypt(b)


def decrypt_bytes(b: bytes) -> bytes:
    return fernet().decrypt(b)


class Encrypted(TypeDecorator):
    """A string column encrypted at the application level (Fernet, AES-128-CBC + HMAC)."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt_str(value) if value is not None else None

    def process_result_value(self, value, dialect):
        return decrypt_str(value) if value is not None else None
