"""Local Faster-Whisper STT provider using CTranslate2 (tiny / cpu / int8)."""

from __future__ import annotations

import asyncio
import importlib.util
import io
import logging
import threading
import wave
from typing import Any

from app.config import Settings
from app.schemas import SegmentSchema
from app.services.stt.base import (
    BaseSTTProvider,
    TranscriptionResult,
    detect_script_language,
    resolve_whisper_params,
    sanitize_transcript_text,
)

logger = logging.getLogger(__name__)


class AudioProcessingError(RuntimeError):
    """Raised when incoming audio cannot be decoded or processed by Faster-Whisper."""


def is_faster_whisper_installed() -> bool:
    """Check whether faster_whisper is importable in the current environment."""
    return importlib.util.find_spec("faster_whisper") is not None


class FasterWhisperProvider(BaseSTTProvider):
    """Local open-source Whisper inference using CTranslate2 (`faster-whisper`).

    Near-real-time transcription is achieved via audio buffering and chunk-based
    inference rather than native model streaming.
    """

    provider_name = "faster-whisper"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._models: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()

    @property
    def active_model(self) -> str:
        return self.settings.whisper_model

    def is_model_loaded(self, model_name: str | None = None) -> bool:
        """Return True if the requested Whisper model is already loaded in memory."""
        target_model = (model_name or self.settings.whisper_model).strip() or "tiny"
        return target_model in self._models

    def _get_or_load_model(self, model_name: str | None = None) -> tuple[Any, str]:
        target_model = (model_name or self.settings.whisper_model).strip() or "tiny"
        if target_model in self._models:
            return self._models[target_model], target_model

        with self._lock:
            if target_model in self._models:
                return self._models[target_model], target_model

            from faster_whisper import WhisperModel

            kwargs: dict[str, Any] = {
                "device": self.settings.whisper_device,
                "compute_type": self.settings.whisper_compute_type,
            }
            if self.settings.whisper_download_root.strip():
                kwargs["download_root"] = self.settings.whisper_download_root.strip()

            # Reuse locally cached weights first to avoid redundant network requests
            # on subsequent startups; automatically download only if missing from cache.
            try:
                model = WhisperModel(target_model, local_files_only=True, **kwargs)
                logger.info(
                    "Loaded cached Faster-Whisper model '%s' (device=%s, compute_type=%s)",
                    target_model,
                    self.settings.whisper_device,
                    self.settings.whisper_compute_type,
                )
            except (FileNotFoundError, OSError, RuntimeError, ValueError):
                logger.info(
                    "Faster-Whisper model '%s' not found in cache; downloading automatically...",
                    target_model,
                )
                model = WhisperModel(target_model, local_files_only=False, **kwargs)
                logger.info(
                    "Downloaded and loaded Faster-Whisper model '%s' (device=%s, compute_type=%s)",
                    target_model,
                    self.settings.whisper_device,
                    self.settings.whisper_compute_type,
                )

            self._models[target_model] = model
            return model, target_model

    def warmup(self, model_name: str | None = None) -> str:
        """Ensure the configured Whisper model is downloaded/cached and loaded in memory."""
        _, resolved = self._get_or_load_model(model_name)
        return resolved

    def _decode_audio_source(self, audio_bytes: bytes, filename: str) -> Any:
        """Convert 16kHz mono WAV bytes directly to float32 numpy array when possible."""
        is_wav = len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF"
        if is_wav or filename.lower().endswith(".wav"):
            try:
                import numpy as np

                with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                    if wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == 16000:
                        raw = wf.readframes(wf.getnframes())
                        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                        peak = float(np.max(np.abs(samples))) if samples.size else 0.0
                        # Gently boost quiet mic recordings without amplifying pure background noise.
                        if 0.015 < peak < 0.35:
                            samples = samples * min(6.0, 0.6 / peak)
                        return samples
            except wave.Error as exc:
                raise AudioProcessingError(f"Malformed WAV audio payload: {exc}") from exc
            except Exception as exc:
                raise AudioProcessingError(f"Failed to decode WAV audio: {exc}") from exc
        return io.BytesIO(audio_bytes)

    def _transcribe_sync(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        language_mode: str,
        context_prompt: str | None,
        is_partial: bool,
        model_override: str | None,
    ) -> TranscriptionResult:
        if not audio_bytes:
            raise AudioProcessingError("Audio payload is empty.")

        model, resolved_model = self._get_or_load_model(model_override)
        effective_context = context_prompt if language_mode in ("hi", "en") else None
        whisper_lang, initial_prompt = resolve_whisper_params(language_mode, effective_context)
        audio_input = self._decode_audio_source(audio_bytes, filename)
        is_live_chunk = filename.startswith("stream_")

        try:
            with self._infer_lock:
                transcribe_kwargs: dict[str, Any] = {
                    "language": whisper_lang,
                    "task": "transcribe",
                    "initial_prompt": initial_prompt,
                    "beam_size": 2 if is_partial else 5,
                    "best_of": 1 if is_partial else 3,
                    "temperature": 0.0,
                    "repetition_penalty": 1.15,
                    "no_repeat_ngram_size": 3,
                    "compression_ratio_threshold": 2.2,
                    "log_prob_threshold": -1.0,
                    "condition_on_previous_text": False,
                    "no_speech_threshold": 0.6,
                    "vad_filter": not is_live_chunk,
                }
                if not is_live_chunk:
                    transcribe_kwargs["vad_parameters"] = {"min_silence_duration_ms": 350}

                segments_iter, info = model.transcribe(audio_input, **transcribe_kwargs)

                collected_segments: list[SegmentSchema] = []
                text_parts: list[str] = []
                for idx, seg in enumerate(segments_iter):
                    no_speech_prob = getattr(seg, "no_speech_prob", 0.0) or 0.0
                    avg_logprob = getattr(seg, "avg_logprob", 0.0) or 0.0
                    if no_speech_prob > 0.72 and avg_logprob < -1.0:
                        continue

                    seg_text = sanitize_transcript_text(
                        seg.text,
                        initial_prompt,
                        filter_short_phantom=no_speech_prob > 0.45,
                    )
                    if not seg_text:
                        continue

                    text_parts.append(seg_text)
                    collected_segments.append(
                        SegmentSchema(
                            id=f"seg-{idx + 1}",
                            start=round(float(seg.start), 2),
                            end=round(float(seg.end), 2),
                            text=seg_text,
                            language=detect_script_language(
                                seg_text,
                                getattr(info, "language", None),
                                language_mode,
                            ),
                            confidence=round(max(0.0, min(1.0, 1.0 - no_speech_prob)), 3),
                        )
                    )
        except AudioProcessingError:
            raise
        except Exception as exc:
            raise AudioProcessingError(f"Faster-Whisper could not process audio: {exc}") from exc

        combined_text = " ".join(text_parts).strip()
        detected_lang = detect_script_language(
            combined_text,
            getattr(info, "language", None),
            language_mode,
        )
        duration = round(float(getattr(info, "duration", 0.0) or 0.0), 2)

        return TranscriptionResult(
            text=combined_text,
            detected_language=detected_lang,
            duration_seconds=duration,
            provider=self.provider_name,
            model_name=resolved_model,
            segments=collected_segments,
        )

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
        return await asyncio.to_thread(
            self._transcribe_sync,
            audio_bytes,
            filename=filename,
            language_mode=language_mode,
            context_prompt=context_prompt,
            is_partial=is_partial,
            model_override=model_override,
        )
