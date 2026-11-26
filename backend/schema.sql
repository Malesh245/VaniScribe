-- PostgreSQL schema reference for TranscriptorApp
-- Tables are also automatically initialized on application startup via SQLAlchemy.

CREATE TABLE IF NOT EXISTS transcriptions (
    id VARCHAR(36) PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    text TEXT NOT NULL,
    detected_language VARCHAR(32) NOT NULL DEFAULT 'multilingual',
    language_mode VARCHAR(32) NOT NULL DEFAULT 'multilingual',
    provider VARCHAR(64) NOT NULL DEFAULT 'faster-whisper',
    model_name VARCHAR(120) NOT NULL DEFAULT 'tiny',
    source_type VARCHAR(32) NOT NULL DEFAULT 'live_ws',
    duration_seconds DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    word_count INTEGER NOT NULL DEFAULT 0,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    segments JSONB NOT NULL DEFAULT '[]'::jsonb,
    notes TEXT NOT NULL DEFAULT '',
    is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_transcriptions_created_at ON transcriptions (created_at DESC);
CREATE INDEX IF NOT EXISTS ix_transcriptions_detected_language ON transcriptions (detected_language);
CREATE INDEX IF NOT EXISTS ix_transcriptions_is_pinned ON transcriptions (is_pinned);
