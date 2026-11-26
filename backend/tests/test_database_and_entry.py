"""Tests for PostgreSQL URL/DDL generation, Vercel entrypoint, and local Whisper smoke check."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateTable

from api.index import app as vercel_app
from app.database import build_engine, normalize_database_url
from app.models import Transcription
from app.services.audio import pcm16_to_wav_bytes
from app.services.stt.faster_whisper_provider import is_faster_whisper_installed
from main import app as root_main_app
from tests.test_audio import make_sine_pcm16


def test_postgres_url_normalization_and_serverless_pool() -> None:
    assert (
        normalize_database_url("postgres://user:pass@ep-123.neon.tech/db?sslmode=require")
        == "postgresql+psycopg://user:pass@ep-123.neon.tech/db?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql://user:pass@localhost:5432/transcriptor")
        == "postgresql+psycopg://user:pass@localhost:5432/transcriptor"
    )

    pg_engine = build_engine(
        "postgresql://user:pass@localhost:5432/transcriptor",
        is_serverless=True,
    )
    assert pg_engine.dialect.name == "postgresql"
    assert isinstance(pg_engine.pool, NullPool)
    pg_engine.dispose()


def test_postgres_ddl_compilation() -> None:
    ddl = str(CreateTable(Transcription.__table__).compile(dialect=postgresql.dialect()))
    assert "CREATE TABLE transcriptions" in ddl
    assert "detected_language" in ddl
    assert "JSON" in ddl


def test_vercel_entrypoint_and_capabilities(client: TestClient) -> None:
    assert vercel_app.title
    assert root_main_app is vercel_app
    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["health"] == "/api/health"

    caps = client.get("/api/capabilities")
    assert caps.status_code == 200
    body = caps.json()
    assert len(body["supported_language_modes"]) >= 4
    assert "database_connected" in body


def test_faster_whisper_local_smoke(client: TestClient) -> None:
    if not is_faster_whisper_installed():
        return

    speech_wav = pcm16_to_wav_bytes(make_sine_pcm16(duration_sec=0.8, amplitude=6000))
    resp = client.post(
        "/api/transcribe/chunk",
        files={"file": ("tone.wav", speech_wav, "audio/wav")},
        data={"language_mode": "multilingual", "is_final": "true"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["provider"] == "faster-whisper"
    assert payload["skipped_silence"] is False
