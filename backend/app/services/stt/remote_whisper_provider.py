"""Remote OpenAI-compatible Whisper client for lightweight Vercel serverless deployments."""

from __future__ import annotations

import mimetypes

import httpx

from app.config import Settings
from app.schemas import SegmentSchema
from app.services.audio import inspect_audio_payload
from app.services.stt.base import (
    BaseSTTProvider,
    TranscriptionResult,
    detect_script_language,
    resolve_whisper_params,
    sanitize_transcript_text,
)
from app.services.stt.faster_whisper_provider import AudioProcessingError


class OpenAICompatibleWhisperProvider(BaseSTTProvider):
    """Calls any Whisper `/audio/transcriptions` endpoint (Groq, OpenAI, self-hosted)."""

    provider_name = "whisper-api"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def active_model(self) -> str:
        return self.settings.whisper_remote_model

    def _endpoint_url(self) -> str:
        base = (self.settings.whisper_api_base_url or "https://api.openai.com/v1").rstrip("/")
        if base.endswith("/audio/transcriptions"):
            return base
        return f"{base}/audio/transcriptions"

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
        _ = is_partial
        effective_context = context_prompt if language_mode in ("hi", "en") else None
        whisper_lang, initial_prompt = resolve_whisper_params(language_mode, effective_context)
        model_name = (model_override or self.settings.whisper_remote_model).strip()
        mime_type = mimetypes.guess_type(filename)[0] or "audio/wav"

        headers: dict[str, str] = {}
        if self.settings.whisper_api_key:
            headers["Authorization"] = f"Bearer {self.settings.whisper_api_key}"

        data: dict[str, str] = {
            "model": model_name,
            "response_format": "verbose_json",
            "temperature": "0",
        }
        if whisper_lang:
            data["language"] = whisper_lang
        if initial_prompt:
            data["prompt"] = initial_prompt

        files = {"file": (filename, audio_bytes, mime_type)}

        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                response = await client.post(
                    self._endpoint_url(),
                    headers=headers,
                    data=data,
                    files=files,
                )
                if response.status_code == 400 and "verbose_json" in response.text:
                    data["response_format"] = "json"
                    response = await client.post(
                        self._endpoint_url(),
                        headers=headers,
                        data=data,
                        files=files,
                    )
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            raise AudioProcessingError(f"Remote Whisper request failed: {exc}") from exc

        raw_text = payload.get("text", "")
        cleaned = sanitize_transcript_text(raw_text, initial_prompt, filter_short_phantom=True)
        detected = detect_script_language(cleaned, payload.get("language"), language_mode)

        inspection = inspect_audio_payload(audio_bytes, filename=filename)
        duration = float(payload.get("duration") or inspection.duration_seconds or 0.0)

        segments: list[SegmentSchema] = []
        for idx, item in enumerate(payload.get("segments") or []):
            seg_text = sanitize_transcript_text(item.get("text", ""), initial_prompt)
            if not seg_text:
                continue
            segments.append(
                SegmentSchema(
                    id=f"seg-{idx + 1}",
                    start=round(float(item.get("start", 0.0)), 2),
                    end=round(float(item.get("end", 0.0)), 2),
                    text=seg_text,
                    language=detect_script_language(
                        seg_text, payload.get("language"), language_mode
                    ),
                )
            )
        if not segments and cleaned:
            segments.append(
                SegmentSchema(
                    id="seg-1",
                    start=0.0,
                    end=round(duration, 2),
                    text=cleaned,
                    language=detected,
                )
            )

        return TranscriptionResult(
            text=cleaned,
            detected_language=detected,
            duration_seconds=round(duration, 2),
            provider=self.provider_name,
            model_name=model_name,
            segments=segments,
        )
