"""Audio-buffered WebSocket chunk inference session for near-real-time Faster-Whisper."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.services.audio import (
    compute_pcm16_rms,
    pcm16_duration_seconds,
    pcm16_to_wav_bytes,
)
from app.services.stt.base import BaseSTTProvider

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class BufferedInferenceJob:
    """Self-contained buffered WAV chunk ready for Whisper inference."""

    is_partial: bool
    wav_bytes: bytes
    duration_seconds: float
    language_mode: str
    model_override: str | None
    context_prompt: str
    seg_start: float
    seg_end: float


class RealtimeStreamingSession:
    """Buffers 16kHz mono PCM16 frames and runs chunk-based Faster-Whisper inference.

    Faster-Whisper does not perform native token-level streaming; instead, this
    session tracks an adaptive noise floor, buffers speech with a 250ms pre-roll,
    periodically schedules chunk inference for near-real-time partial updates, and
    commits finalized segments when speech pauses.
    """

    def __init__(
        self,
        provider: BaseSTTProvider,
        settings: Settings,
        *,
        language_mode: str = "multilingual",
        model_override: str | None = None,
    ) -> None:
        self.provider = provider
        self.settings = settings
        self.language_mode = language_mode
        self.model_override = model_override

        self.sample_rate = settings.stream_sample_rate
        self._session_id = uuid.uuid4().hex[:8]
        self._pre_roll_max_bytes = int(self.sample_rate * 2 * 0.25)  # 250ms onset pre-roll
        self._partial_step_bytes = int(
            self.sample_rate * 2 * (settings.stream_partial_interval_ms / 1000.0)
        )

        self._pre_roll = bytearray()
        self._utterance = bytearray()
        self._speech_active = False
        self._trailing_silence_ms = 0.0
        self._bytes_since_partial = 0
        self._timeline_offset = 0.0
        self._committed_context = ""
        self._segment_seq = 0
        self._last_partial_text = ""
        self._noise_floor_rms = settings.vad_rms_threshold * 0.5

    def update_config(
        self,
        *,
        language_mode: str | None = None,
        model_override: str | None = None,
    ) -> None:
        """Update active language mode or model mid-session."""
        if language_mode:
            self.language_mode = language_mode
        if model_override is not None:
            self.model_override = model_override or None

    def _effective_vad_threshold(self) -> float:
        adaptive = self._noise_floor_rms * 2.2
        return min(0.045, max(self.settings.vad_rms_threshold, adaptive))

    def feed_pcm_chunk(self, pcm_bytes: bytes) -> list[BufferedInferenceJob]:
        """Buffer PCM16 bytes synchronously and emit ready partial/final chunk jobs."""
        usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
        if usable_len < 2:
            return []

        aligned_bytes = pcm_bytes[:usable_len]
        rms = compute_pcm16_rms(aligned_bytes)
        chunk_ms = (len(aligned_bytes) / float(self.sample_rate * 2)) * 1000.0
        threshold = self._effective_vad_threshold()

        if rms >= threshold:
            if not self._speech_active:
                self._speech_active = True
                if self._pre_roll:
                    self._utterance.extend(self._pre_roll)
                    self._pre_roll.clear()
            self._trailing_silence_ms = 0.0
            self._utterance.extend(aligned_bytes)
            self._bytes_since_partial += len(aligned_bytes)
        else:
            # Adapt noise floor gently on non-speech frames.
            self._noise_floor_rms = 0.92 * self._noise_floor_rms + 0.08 * rms
            if self._speech_active:
                self._utterance.extend(aligned_bytes)
                self._trailing_silence_ms += chunk_ms
            else:
                self._pre_roll.extend(aligned_bytes)
                if len(self._pre_roll) > self._pre_roll_max_bytes:
                    del self._pre_roll[: len(self._pre_roll) - self._pre_roll_max_bytes]
                return []

        utterance_duration = pcm16_duration_seconds(self._utterance, self.sample_rate)

        should_commit = (
            self._trailing_silence_ms >= self.settings.vad_silence_commit_ms
            or utterance_duration >= self.settings.max_utterance_seconds
        )
        if should_commit:
            final_job = self.pop_final_job()
            return [final_job] if final_job is not None else []

        if utterance_duration >= 0.55 and self._bytes_since_partial >= self._partial_step_bytes:
            self._bytes_since_partial = 0
            wav_bytes = pcm16_to_wav_bytes(bytes(self._utterance), self.sample_rate)
            return [
                BufferedInferenceJob(
                    is_partial=True,
                    wav_bytes=wav_bytes,
                    duration_seconds=round(utterance_duration, 2),
                    language_mode=self.language_mode,
                    model_override=self.model_override,
                    context_prompt=self._committed_context,
                    seg_start=round(self._timeline_offset, 2),
                    seg_end=round(self._timeline_offset + utterance_duration, 2),
                )
            ]

        return []

    def pop_final_job(self) -> BufferedInferenceJob | None:
        """Snapshot the active utterance into a final chunk job and reset buffer."""
        if not self._utterance:
            self._reset_utterance_state()
            return None

        utterance_bytes = bytes(self._utterance)
        utterance_duration = pcm16_duration_seconds(utterance_bytes, self.sample_rate)
        min_rms = max(self.settings.vad_rms_threshold * 0.5, self._noise_floor_rms * 1.2)
        self._reset_utterance_state()

        if utterance_duration < 0.25 or compute_pcm16_rms(utterance_bytes) < min_rms:
            self._timeline_offset += utterance_duration
            return None

        seg_start = round(self._timeline_offset, 2)
        seg_end = round(self._timeline_offset + utterance_duration, 2)
        self._timeline_offset = seg_end

        return BufferedInferenceJob(
            is_partial=False,
            wav_bytes=pcm16_to_wav_bytes(utterance_bytes, self.sample_rate),
            duration_seconds=round(utterance_duration, 2),
            language_mode=self.language_mode,
            model_override=self.model_override,
            context_prompt=self._committed_context,
            seg_start=seg_start,
            seg_end=seg_end,
        )

    async def execute_job(self, job: BufferedInferenceJob) -> dict[str, Any] | None:
        """Run Faster-Whisper on a prepared chunk job and format outbound WebSocket event."""
        filename = "stream_partial.wav" if job.is_partial else "stream_final.wav"
        result = await self.provider.transcribe_audio(
            job.wav_bytes,
            filename=filename,
            language_mode=job.language_mode,
            context_prompt=job.context_prompt,
            is_partial=job.is_partial,
            model_override=job.model_override,
        )

        if not result.text:
            return None

        if job.is_partial:
            if result.text == self._last_partial_text:
                return None
            self._last_partial_text = result.text
            return {
                "type": "partial",
                "text": result.text,
                "detected_language": result.detected_language,
                "duration_seconds": job.duration_seconds,
                "provider": result.provider,
                "model_name": result.model_name,
            }

        self._segment_seq += 1
        self._committed_context = f"{self._committed_context} {result.text}".strip()[-300:]

        return {
            "type": "final",
            "text": result.text,
            "detected_language": result.detected_language,
            "duration_seconds": job.duration_seconds,
            "provider": result.provider,
            "model_name": result.model_name,
            "segment": {
                "id": f"live-{self._session_id}-{self._segment_seq}",
                "start": job.seg_start,
                "end": job.seg_end,
                "text": result.text,
                "language": result.detected_language,
            },
        }

    async def process_pcm_chunk(self, pcm_bytes: bytes) -> list[dict[str, Any]]:
        """Convenience async wrapper used by tests and sequential callers."""
        jobs = self.feed_pcm_chunk(pcm_bytes)
        events: list[dict[str, Any]] = []
        for job in jobs:
            event = await self.execute_job(job)
            if event is not None:
                events.append(event)
        return events

    async def flush_utterance(self) -> dict[str, Any] | None:
        """Finalize any buffered speech into a committed transcript segment."""
        job = self.pop_final_job()
        if job is None:
            return None
        return await self.execute_job(job)

    def _reset_utterance_state(self) -> None:
        self._utterance.clear()
        self._speech_active = False
        self._trailing_silence_ms = 0.0
        self._bytes_since_partial = 0
        self._last_partial_text = ""
