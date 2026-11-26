"""Tests for WAV/PCM16 encoding, inspection, and energy VAD thresholds."""

from __future__ import annotations

import math
import struct

from app.services.audio import (
    compute_pcm16_rms,
    inspect_audio_payload,
    pcm16_duration_seconds,
    pcm16_to_wav_bytes,
)


def make_sine_pcm16(duration_sec: float = 1.0, amplitude: int = 8000, sample_rate: int = 16000) -> bytes:
    """Generate mono 16-bit PCM sine wave bytes."""
    total_samples = int(duration_sec * sample_rate)
    frames = bytearray()
    for idx in range(total_samples):
        val = int(amplitude * math.sin(2.0 * math.pi * 440.0 * idx / sample_rate))
        frames.extend(struct.pack("<h", val))
    return bytes(frames)


def test_wav_roundtrip_and_energy_detection() -> None:
    pcm = make_sine_pcm16(duration_sec=1.0, amplitude=9000)
    wav_data = pcm16_to_wav_bytes(pcm, sample_rate=16000)

    inspection = inspect_audio_payload(wav_data, filename="sample.wav", rms_threshold=0.01)
    assert inspection.is_wav is True
    assert inspection.sample_rate == 16000
    assert inspection.channels == 1
    assert abs(inspection.duration_seconds - 1.0) < 0.01
    assert inspection.rms_energy > 0.1
    assert inspection.has_speech is True


def test_silent_wav_is_gated_out() -> None:
    silent_pcm = b"\x00\x00" * 16000  # 1 second of silence
    wav_data = pcm16_to_wav_bytes(silent_pcm, sample_rate=16000)

    inspection = inspect_audio_payload(wav_data, filename="silence.wav", rms_threshold=0.008)
    assert inspection.is_wav is True
    assert inspection.rms_energy == 0.0
    assert inspection.has_speech is False
    assert compute_pcm16_rms(silent_pcm) == 0.0
    assert pcm16_duration_seconds(silent_pcm, 16000) == 1.0
