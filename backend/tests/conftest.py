"""Shared pytest fixtures for database isolation and fake STT provider testing."""

from __future__ import annotations

import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# Default in-memory SQLite at import time unless overridden via TEST_DATABASE_URL
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.database import Base, get_db
from app.main import app
from app.schemas import SegmentSchema
from app.services.stt.base import BaseSTTProvider, TranscriptionResult


class MockMultilingualSTTProvider(BaseSTTProvider):
    """Deterministic STT test double simulating Hindi + English Whisper responses."""

    provider_name = "mock-whisper"

    @property
    def active_model(self) -> str:
        return "mock-tiny"

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.wav",
        language_mode: str = "multilingual",
        context_prompt: str | None = None,
        is_partial: bool = False,
        model_override: str | None = None,
    ) -> TranscriptionResult:
        text = "आज का project update बहुत अच्छा है" if not is_partial else "आज का project"
        return TranscriptionResult(
            text=text,
            detected_language="hi-en",
            duration_seconds=1.25,
            provider=self.provider_name,
            model_name=model_override or self.active_model,
            segments=[
                SegmentSchema(
                    id="seg-1",
                    start=0.0,
                    end=1.25,
                    text=text,
                    language="hi-en",
                    confidence=0.96,
                )
            ],
        )


@pytest.fixture
def db_session(tmp_path) -> Generator[Session, None, None]:
    """Provide an isolated database session (PostgreSQL if TEST_DATABASE_URL set, else SQLite)."""
    test_url = os.environ.get("TEST_DATABASE_URL")
    if test_url:
        engine = create_engine(test_url, future=True)
    else:
        db_file = tmp_path / "test_suite.db"
        engine = create_engine(
            f"sqlite:///{db_file}",
            connect_args={"check_same_thread": False},
            future=True,
        )

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to the isolated test database session."""

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
