"""Tests for multilingual Hinglish prompt helpers and Faster-Whisper provider factory."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.config import Settings
from app.services.stt.base import (
    detect_script_language,
    resolve_whisper_params,
    sanitize_transcript_text,
)
from app.services.stt.factory import describe_stt_runtime, get_stt_provider
from app.services.stt.faster_whisper_provider import FasterWhisperProvider


def test_hinglish_prompt_and_script_detection() -> None:
    lang, prompt = resolve_whisper_params("multilingual", "earlier context")
    assert lang is None
    assert prompt is not None
    assert "नमस्ते" in prompt and "earlier context" in prompt

    assert detect_script_language("आज meeting बहुत अच्छी रही", "hi", "multilingual") == "hi-en"
    assert detect_script_language("नमस्ते आप कैसे हैं", "hi", "multilingual") == "hi"
    assert detect_script_language("Aaj meeting acchi rahi", "en", "hinglish_latin") == "hi-en"


def test_sanitize_drops_echoed_prompt_and_phantoms() -> None:
    _, prompt = resolve_whisper_params("multilingual")
    assert sanitize_transcript_text(prompt or "", prompt) == ""
    assert sanitize_transcript_text("Thank you.", filter_short_phantom=True) == ""
    assert sanitize_transcript_text("  Hello   दुनिया  ") == "Hello दुनिया"


def test_factory_returns_faster_whisper_defaults() -> None:
    settings = Settings(database_url="sqlite:///./ignored.db")
    assert settings.whisper_model == "tiny"
    assert settings.whisper_device == "cpu"
    assert settings.whisper_compute_type == "int8"

    provider = get_stt_provider(settings=settings)
    assert provider is not None
    assert provider.provider_name == "faster-whisper"
    assert provider.active_model == "tiny"

    caps = describe_stt_runtime(settings)
    assert caps["stt_available"] is True
    assert caps["active_provider"] == "faster-whisper"
    assert caps["active_model"] == "tiny"
    assert caps["available_models"] == ["tiny"]


def test_model_auto_downloads_on_cache_miss_and_reuses_cache() -> None:
    settings = Settings(database_url="sqlite:///./ignored.db")
    provider = FasterWhisperProvider(settings)
    fake_model = MagicMock()

    with patch("faster_whisper.WhisperModel", side_effect=[FileNotFoundError("not cached"), fake_model]) as mock_cls:
        loaded = provider.warmup()
        assert loaded == "tiny"
        assert mock_cls.call_count == 2
        assert mock_cls.call_args_list[0].kwargs["local_files_only"] is True
        assert mock_cls.call_args_list[1].kwargs["local_files_only"] is False
        assert provider.is_model_loaded("tiny") is True

        # Second call reuses in-memory loaded model without invoking WhisperModel again
        assert provider.warmup() == "tiny"
        assert mock_cls.call_count == 2


def test_serverless_fallback_when_faster_whisper_absent() -> None:
    settings = Settings(
        database_url="sqlite:///./ignored.db",
        whisper_api_base_url="https://api.groq.com/openai/v1",
        whisper_api_key="test-key",
        whisper_remote_model="whisper-large-v3-turbo",
    )
    with patch("app.services.stt.factory.is_faster_whisper_installed", return_value=False):
        provider = get_stt_provider(settings=settings)
        assert provider is not None
        assert provider.provider_name == "whisper-api"
        assert provider.active_model == "whisper-large-v3-turbo"

        no_key_settings = Settings(database_url="sqlite:///./ignored.db")
        caps = describe_stt_runtime(no_key_settings)
        assert caps["stt_available"] is False
        assert "WHISPER_API_BASE_URL" in caps["notice"]
