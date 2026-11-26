"""Pydantic v2 schemas for CRUD, streaming, and capability endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

LanguageMode = Literal["multilingual", "hinglish_latin", "hi", "en", "auto"]
SourceType = Literal["live_ws", "live_http", "file_upload", "browser_live", "manual"]


class SegmentSchema(BaseModel):
    """Timestamped utterance segment inside a transcription."""

    id: str | None = None
    start: float = 0.0
    end: float = 0.0
    text: str
    language: str = "multilingual"
    confidence: float | None = None


class TranscriptionCreate(BaseModel):
    """Request payload for creating a new saved transcription."""

    title: str | None = Field(default=None, max_length=255)
    text: str = Field(..., min_length=1)
    detected_language: str = Field(default="multilingual", max_length=32)
    language_mode: str = Field(default="multilingual", max_length=32)
    provider: str = Field(default="faster-whisper", max_length=64)
    model_name: str = Field(default="tiny", max_length=120)
    source_type: SourceType = "live_ws"
    duration_seconds: float = Field(default=0.0, ge=0.0)
    tags: list[str] = Field(default_factory=list)
    segments: list[SegmentSchema] = Field(default_factory=list)
    notes: str = ""
    is_pinned: bool = False

    @field_validator("text")
    @classmethod
    def validate_non_blank_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Transcription text cannot be blank.")
        return cleaned

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        normalized: list[str] = []
        for item in value:
            tag = item.strip().lower()
            if tag and tag not in seen:
                seen.add(tag)
                normalized.append(tag[:40])
        return normalized[:15]


class TranscriptionUpdate(BaseModel):
    """Request payload for updating an existing transcription."""

    title: str | None = Field(default=None, max_length=255)
    text: str | None = None
    detected_language: str | None = Field(default=None, max_length=32)
    language_mode: str | None = Field(default=None, max_length=32)
    tags: list[str] | None = None
    segments: list[SegmentSchema] | None = None
    notes: str | None = None
    is_pinned: bool | None = None

    @field_validator("text")
    @classmethod
    def validate_non_blank_if_provided(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Transcription text cannot be blank.")
        return cleaned

    @field_validator("tags")
    @classmethod
    def normalize_optional_tags(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        seen: set[str] = set()
        normalized: list[str] = []
        for item in value:
            tag = item.strip().lower()
            if tag and tag not in seen:
                seen.add(tag)
                normalized.append(tag[:40])
        return normalized[:15]


class TranscriptionRead(BaseModel):
    """Serialized transcription response object."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    text: str
    detected_language: str
    language_mode: str
    provider: str
    model_name: str
    source_type: str
    duration_seconds: float
    word_count: int
    tags: list[str]
    segments: list[dict[str, Any]]
    notes: str
    is_pinned: bool
    created_at: datetime
    updated_at: datetime


class TranscriptionStats(BaseModel):
    """Aggregate analytics across stored transcriptions."""

    total_count: int
    total_words: int
    total_duration_seconds: float
    pinned_count: int
    languages: dict[str, int]


class TranscriptionListResponse(BaseModel):
    """Paginated list response with aggregate stats."""

    items: list[TranscriptionRead]
    total: int
    limit: int
    offset: int
    stats: TranscriptionStats


class BulkDeleteRequest(BaseModel):
    """Request payload for deleting multiple transcriptions."""

    ids: list[str] = Field(..., min_length=1, max_length=100)


class ChunkTranscriptionResponse(BaseModel):
    """Response returned by HTTP streaming chunk and audio file upload endpoints."""

    text: str
    detected_language: str
    duration_seconds: float
    is_final: bool
    skipped_silence: bool = False
    provider: str
    model_name: str
    segments: list[SegmentSchema] = Field(default_factory=list)


class TTSRequest(BaseModel):
    """Request payload for optional backend Text-to-Speech synthesis."""

    text: str = Field(..., min_length=1, max_length=2000)
    language: str = "multilingual"


class CapabilitiesResponse(BaseModel):
    """Reports backend runtime capabilities to the frontend."""

    app_name: str
    version: str
    is_serverless: bool
    websocket_supported: bool
    database_connected: bool
    database_dialect: str
    stt_available: bool
    active_provider: str | None
    active_model: str | None
    available_models: list[str]
    supported_language_modes: list[dict[str, str]]
    tts_backend_available: bool
    notice: str | None = None
