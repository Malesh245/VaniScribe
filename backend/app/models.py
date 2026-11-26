"""SQLAlchemy ORM models for stored multilingual transcriptions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class Transcription(Base):
    """Persisted speech-to-text transcription record."""

    __tablename__ = "transcriptions"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    detected_language: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="multilingual",
        index=True,
    )
    language_mode: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="multilingual",
    )
    provider: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="faster-whisper",
    )
    model_name: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        default="tiny",
    )
    source_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="live_ws",
    )
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    segments: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_pinned: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )
