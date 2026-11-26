"""Optional Text-to-Speech backend service (browser Web Speech Synthesis is default)."""

from __future__ import annotations

from app.config import Settings


class TTSNotConfiguredError(RuntimeError):
    """Raised when no optional external TTS endpoint is configured."""


def is_tts_backend_configured(settings: Settings) -> bool:
    """Return True if a custom TTS endpoint URL is configured."""
    return bool(settings.tts_api_url.strip())


async def synthesize_speech(text: str, language: str, settings: Settings) -> tuple[bytes, str]:
    """Synthesize spoken audio using a custom TTS_API_URL if configured."""
    if settings.tts_api_url.strip():
        import httpx

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if settings.tts_api_key:
            headers["Authorization"] = f"Bearer {settings.tts_api_key}"

        payload = {
            "model": "tts-1",
            "input": text,
            "voice": "alloy",
            "language": language,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(settings.tts_api_url, headers=headers, json=payload)
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "audio/mpeg")
            return resp.content, content_type

    raise TTSNotConfiguredError(
        "No backend TTS_API_URL configured; browser Web Speech Synthesis handles playback."
    )
