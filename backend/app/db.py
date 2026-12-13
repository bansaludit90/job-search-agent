"""Database engine. Uses SQLCipher (whole-file AES-256) when the `sqlcipher3`
module is installed; otherwise plain SQLite with field-level encryption only.
The active mode is shown in the dashboard's Security panel.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import crypto
from .config import settings

try:  # pragma: no cover - depends on platform wheel
    import sqlcipher3  # type: ignore
    HAVE_SQLCIPHER = True
except Exception:  # pragma: no cover
    sqlcipher3 = None
    HAVE_SQLCIPHER = False


class Base(DeclarativeBase):
    pass


engine = None
SessionLocal = sessionmaker(expire_on_commit=False)
DB_MODE = "uninitialized"


def init_engine(url: str | None = None):
    """Create the engine. `url` lets tests use an in-memory database."""
    global engine, DB_MODE
    settings.ensure_dirs()
    if url:
        from sqlalchemy.pool import StaticPool
        engine = create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
        DB_MODE = "sqlite-test"
    elif HAVE_SQLCIPHER:
        key = crypto.db_key()
        path = str(settings.db_path)

        def creator():
            conn = sqlcipher3.connect(path, check_same_thread=False)
            conn.execute(f"PRAGMA key = \"x'{key}'\"")
            conn.execute("PRAGMA foreign_keys = ON")
            return conn

        engine = create_engine("sqlite://", creator=creator)
        DB_MODE = "sqlcipher"
    else:
        path = str(settings.db_path)
        engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _fk(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys = ON")

        DB_MODE = "sqlite+field-encryption"
    SessionLocal.configure(bind=engine)
    from . import models  # noqa: F401  (register tables)
    Base.metadata.create_all(engine)
    return engine


@contextmanager
def session_scope():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_db():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
