"""Lightweight audio parsing, WAV encapsulation, and RMS energy VAD helpers.

Implemented with Python standard library modules so Vercel serverless deployments
do not require heavy native dependencies like numpy or ffmpeg for PCM/WAV chunks.
"""

from __future__ import annotations

import array
import io
import math
import wave
from dataclasses import dataclass


@dataclass(slots=True)
class AudioInspection:
    """Metadata and speech-activity assessment for an audio payload."""

    is_wav: bool
    sample_rate: int
    channels: int
    duration_seconds: float
    rms_energy: float
    has_speech: bool
    pcm16_bytes: bytes | None = None


def pcm16_to_wav_bytes(
    pcm_bytes: bytes,
    sample_rate: int = 16000,
    channels: int = 1,
) -> bytes:
    """Wrap raw little-endian 16-bit PCM frames in a standard RIFF/WAVE container."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buffer.getvalue()


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute normalized [0.0, 1.0] RMS energy for 16-bit little-endian PCM bytes."""
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable_len < 2:
        return 0.0

    samples = array.array("h")
    samples.frombytes(pcm_bytes[:usable_len])
    if not samples:
        return 0.0

    sum_squares = sum(sample * sample for sample in samples)
    rms_raw = math.sqrt(sum_squares / len(samples))
    return min(1.0, rms_raw / 32768.0)


def inspect_audio_payload(
    audio_bytes: bytes,
    filename: str = "audio.wav",
    rms_threshold: float = 0.008,
) -> AudioInspection:
    """Inspect an uploaded or streamed audio buffer for duration and RMS energy."""
    is_riff_wav = len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE"
    if not is_riff_wav and not filename.lower().endswith(".wav"):
        return AudioInspection(
            is_wav=False,
            sample_rate=16000,
            channels=1,
            duration_seconds=0.0,
            rms_energy=1.0,
            has_speech=len(audio_bytes) > 0,
            pcm16_bytes=None,
        )

    if is_riff_wav:
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                channels = wf.getnchannels()
                sample_width = wf.getsampwidth()
                sample_rate = wf.getframerate()
                num_frames = wf.getnframes()
                frames = wf.readframes(num_frames)
                duration = num_frames / float(sample_rate or 16000)
                if sample_width == 2:
                    rms = compute_pcm16_rms(frames)
                    return AudioInspection(
                        is_wav=True,
                        sample_rate=sample_rate,
                        channels=channels,
                        duration_seconds=duration,
                        rms_energy=rms,
                        has_speech=rms >= rms_threshold and duration >= 0.2,
                        pcm16_bytes=frames if channels == 1 else None,
                    )
                return AudioInspection(
                    is_wav=True,
                    sample_rate=sample_rate,
                    channels=channels,
                    duration_seconds=duration,
                    rms_energy=1.0,
                    has_speech=duration >= 0.2,
                    pcm16_bytes=None,
                )
        except wave.Error:
            pass

    return AudioInspection(
        is_wav=False,
        sample_rate=16000,
        channels=1,
        duration_seconds=0.0,
        rms_energy=1.0,
        has_speech=len(audio_bytes) > 0,
        pcm16_bytes=None,
    )


def pcm16_duration_seconds(pcm_bytes: bytes, sample_rate: int = 16000, channels: int = 1) -> float:
    """Calculate audio duration in seconds from raw 16-bit PCM byte length."""
    bytes_per_second = max(1, sample_rate * channels * 2)
    return len(pcm_bytes) / float(bytes_per_second)
