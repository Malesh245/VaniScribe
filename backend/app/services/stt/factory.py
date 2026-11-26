"""Provider factory prioritizing local Faster-Whisper with serverless Whisper API fallback."""

from __future__ import annotations

from functools import lru_cache

from app.config import Settings, get_settings
from app.services.stt.base import BaseSTTProvider
from app.services.stt.faster_whisper_provider import (
    FasterWhisperProvider,
    is_faster_whisper_installed,
)
from app.services.stt.remote_whisper_provider import OpenAICompatibleWhisperProvider


@lru_cache
def _cached_faster_whisper() -> FasterWhisperProvider:
    return FasterWhisperProvider(get_settings())


def get_stt_provider(
    preferred: str | None = None,
    settings: Settings | None = None,
) -> BaseSTTProvider | None:
    """Resolve local Faster-Whisper first, or remote Whisper API when running on Vercel."""
    _ = preferred
    cfg = settings or get_settings()
    if is_faster_whisper_installed():
        if settings is not None and settings is not get_settings():
            return FasterWhisperProvider(settings)
        return _cached_faster_whisper()

    if cfg.whisper_api_key or cfg.whisper_api_base_url:
        return OpenAICompatibleWhisperProvider(cfg)

    return None


def preload_stt_model(settings: Settings | None = None) -> str | None:
    """Download/cache and load the configured Faster-Whisper model on startup."""
    provider = get_stt_provider(settings=settings)
    if isinstance(provider, FasterWhisperProvider):
        return provider.warmup()
    return None


def describe_stt_runtime(settings: Settings | None = None) -> dict:
    """Return runtime capability details for `/api/capabilities`."""
    cfg = settings or get_settings()
    provider = get_stt_provider(settings=cfg)

    if provider is not None:
        return {
            "stt_available": True,
            "active_provider": provider.provider_name,
            "active_model": provider.active_model,
            "available_models": [provider.active_model],
            "notice": None,
        }

    return {
        "stt_available": False,
        "active_provider": None,
        "active_model": None,
        "available_models": [],
        "notice": (
            "Serverless mode: browser speech input active. Add WHISPER_API_BASE_URL and "
            "WHISPER_API_KEY in Vercel to enable remote Whisper chunk transcription"
        ),
    }
