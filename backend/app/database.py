"""Database engine and session management supporting PostgreSQL and test SQLite."""

from __future__ import annotations

import logging
from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base declarative class for SQLAlchemy ORM models."""


def normalize_database_url(raw_url: str) -> str:
    """Normalize Postgres scheme strings to SQLAlchemy's psycopg3 dialect."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def build_engine(database_url: str | None = None, *, is_serverless: bool | None = None) -> Engine:
    """Create a SQLAlchemy engine tuned for local servers or Vercel serverless functions."""
    settings = get_settings()
    resolved_url = normalize_database_url(database_url or settings.database_url)
    serverless = settings.is_serverless if is_serverless is None else is_serverless

    kwargs: dict = {
        "echo": settings.sql_echo,
        "future": True,
    }

    if resolved_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    elif serverless:
        kwargs["poolclass"] = NullPool
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10

    return create_engine(resolved_url, **kwargs)


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

_db_initialized = False


def init_db(target_engine: Engine | None = None) -> bool:
    """Create tables if they do not exist; returns True when database is reachable."""
    global _db_initialized
    active_engine = target_engine or engine
    try:
        # Import models so Base.metadata has all table definitions registered.
        import app.models  # noqa: F401

        Base.metadata.create_all(bind=active_engine)
        _db_initialized = True
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Database initialization deferred: %s", exc)
        return False


def ensure_db_ready() -> None:
    """Lazily initialize database schema on first request (helpful in serverless cold starts)."""
    if not _db_initialized:
        init_db()


def check_db_health(target_engine: Engine | None = None) -> tuple[bool, str, str]:
    """Check database connectivity and dialect name."""
    active_engine = target_engine or engine
    dialect = active_engine.dialect.name
    try:
        with active_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, dialect, "connected"
    except Exception as exc:  # noqa: BLE001
        return False, dialect, str(exc)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    ensure_db_ready()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
