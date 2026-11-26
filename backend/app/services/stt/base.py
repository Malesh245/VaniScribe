"""Abstract Speech-to-Text provider interface and multilingual Hinglish helpers."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.schemas import SegmentSchema

SUPPORTED_LANGUAGE_MODES: list[dict[str, str]] = [
    {
        "id": "multilingual",
        "label": "Multilingual (हिन्दी + EN)",
        "description": "Transcribes mixed Hindi (Devanagari) and English sentences naturally.",
    },
    {
        "id": "hinglish_latin",
        "label": "Hinglish (Roman)",
        "description": "Biases Whisper toward Romanized Hindi mixed with English.",
    },
    {
        "id": "hi",
        "label": "Hindi (हिन्दी)",
        "description": "Forces Hindi transcription mode.",
    },
    {
        "id": "en",
        "label": "English",
        "description": "Forces English transcription mode.",
    },
    {
        "id": "auto",
        "label": "Auto",
        "description": "Unbiased 99-language Whisper auto-detection.",
    },
]

_MULTILINGUAL_PROMPT = "नमस्ते, hello."
_HINGLISH_LATIN_PROMPT = "Namaste, hello, aaj hum English aur Hindi mein baat kar rahe hain."

# Common phantom phrases produced by Whisper on pure background noise.
_KNOWN_PHANTOM_EXACT = {
    "thank you.",
    "thank you",
    "thanks for watching.",
    "thanks for watching!",
    "subtitles by the amara.org community",
    "you",
    "bye.",
    "bye",
    "धन्यवाद",
    "धन्यवाद।",
}

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")


@dataclass(slots=True)
class TranscriptionResult:
    """Normalized output returned by any STT backend provider."""

    text: str
    detected_language: str
    duration_seconds: float
    provider: str
    model_name: str
    segments: list[SegmentSchema] = field(default_factory=list)


def resolve_whisper_params(
    language_mode: str,
    context_prompt: str | None = None,
) -> tuple[str | None, str | None]:
    """Map UI language mode and optional rolling context to (language, initial_prompt)."""
    base_prompt: str | None = None
    whisper_lang: str | None = None

    if language_mode == "multilingual":
        whisper_lang = None
        base_prompt = _MULTILINGUAL_PROMPT
    elif language_mode == "hinglish_latin":
        whisper_lang = None
        base_prompt = _HINGLISH_LATIN_PROMPT
    elif language_mode == "hi":
        whisper_lang = "hi"
        base_prompt = "नमस्ते।"
    elif language_mode == "en":
        whisper_lang = "en"
        base_prompt = None
    else:
        whisper_lang = None
        base_prompt = None

    # Keep only complete trailing words to avoid splitting UTF-8 / Devanagari clusters.
    tail_words = (context_prompt or "").strip().split()[-12:]
    tail = " ".join(tail_words)
    if tail and base_prompt:
        prompt = f"{base_prompt} {tail}"
    elif tail:
        prompt = tail
    else:
        prompt = base_prompt

    return whisper_lang, prompt


def detect_script_language(
    text: str,
    whisper_detected_lang: str | None = None,
    language_mode: str = "multilingual",
) -> str:
    """Infer whether output mixes Hindi & English (`hi-en`) or uses a single language."""
    has_devanagari = bool(_DEVANAGARI_RE.search(text))
    has_latin = bool(_LATIN_WORD_RE.search(text))

    if has_devanagari and has_latin:
        return "hi-en"
    if has_devanagari:
        return "hi"
    if language_mode == "hinglish_latin" and has_latin:
        return "hi-en"
    if whisper_detected_lang:
        return whisper_detected_lang
    return "en" if has_latin else language_mode


def sanitize_transcript_text(
    text: str,
    prompt: str | None = None,
    *,
    filter_short_phantom: bool = False,
) -> str:
    """Clean whitespace and drop echoed prompt strings or known silence hallucinations."""
    cleaned = " ".join((text or "").split()).strip()
    if not cleaned:
        return ""

    for seed in (_MULTILINGUAL_PROMPT, _HINGLISH_LATIN_PROMPT, prompt or ""):
        if seed and cleaned.lower() == seed.strip().lower():
            return ""
        if seed and seed.strip() in cleaned:
            cleaned = cleaned.replace(seed.strip(), "").strip()

    if filter_short_phantom and cleaned.lower() in _KNOWN_PHANTOM_EXACT:
        return ""

    return cleaned


class BaseSTTProvider(ABC):
    """Contract implemented by local and remote Speech-to-Text providers."""

    provider_name: str = "unknown"

    @property
    @abstractmethod
    def active_model(self) -> str:
        """Return model identifier currently configured for this provider."""

    @abstractmethod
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
        """Transcribe WAV/PCM/compressed audio bytes into text and segments."""
