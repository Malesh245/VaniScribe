"""Tests for WebSocket buffered chunk streaming, error handling, and file upload."""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.services.audio import pcm16_to_wav_bytes
from app.services.stt.faster_whisper_provider import AudioProcessingError
from tests.conftest import MockMultilingualSTTProvider
from tests.test_audio import make_sine_pcm16


def test_http_chunk_streaming_and_silence_skip(client: TestClient) -> None:
    mock_provider = MockMultilingualSTTProvider()
    with patch("app.routers.speech.get_stt_provider", return_value=mock_provider):
        silent_wav = pcm16_to_wav_bytes(b"\x00\x00" * 16000)
        silent_resp = client.post(
            "/api/transcribe/chunk",
            files={"file": ("silence.wav", silent_wav, "audio/wav")},
            data={"language_mode": "multilingual", "is_final": "false"},
        )
        assert silent_resp.status_code == 200
        assert silent_resp.json()["skipped_silence"] is True
        assert silent_resp.json()["text"] == ""

        speech_wav = pcm16_to_wav_bytes(make_sine_pcm16(duration_sec=1.0, amplitude=8500))
        speech_resp = client.post(
            "/api/transcribe/chunk",
            files={"file": ("speech.wav", speech_wav, "audio/wav")},
            data={"language_mode": "multilingual", "is_final": "true"},
        )
        assert speech_resp.status_code == 200
        data = speech_resp.json()
        assert data["skipped_silence"] is False
        assert "project update" in data["text"]
        assert data["detected_language"] == "hi-en"


def test_file_upload_saves_to_db(client: TestClient) -> None:
    mock_provider = MockMultilingualSTTProvider()
    speech_wav = pcm16_to_wav_bytes(make_sine_pcm16(duration_sec=1.2, amplitude=9000))

    with patch("app.routers.speech.get_stt_provider", return_value=mock_provider):
        resp = client.post(
            "/api/transcribe/file",
            files={"file": ("hinglish_demo.wav", speech_wav, "audio/wav")},
            data={"language_mode": "multilingual", "save_to_db": "true", "tags": "demo,hindi"},
        )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["saved_record"] is not None
    assert payload["saved_record"]["source_type"] == "file_upload"
    assert payload["saved_record"]["tags"] == ["demo", "hindi"]

    listing = client.get("/api/transcriptions").json()
    assert listing["total"] == 1


def test_websocket_realtime_streaming(client: TestClient) -> None:
    mock_provider = MockMultilingualSTTProvider()
    pcm_speech = make_sine_pcm16(duration_sec=1.1, amplitude=9000)

    with (
        patch("app.routers.speech.get_stt_provider", return_value=mock_provider),
        client.websocket_connect("/ws/transcribe?language_mode=multilingual") as ws,
    ):
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        assert ready["provider"] == "mock-whisper"

        ws.send_bytes(pcm_speech)
        partial_msg = ws.receive_json()
        assert partial_msg["type"] == "partial"
        assert "आज का" in partial_msg["text"]

        ws.send_json({"type": "stop"})
        final_msg = ws.receive_json()
        assert final_msg["type"] == "final"
        assert "project update" in final_msg["text"]
        assert final_msg["segment"]["language"] == "hi-en"

        stopped = ws.receive_json()
        assert stopped["type"] == "stopped"


def test_websocket_and_upload_error_handling(client: TestClient) -> None:
    class FailingSTTProvider(MockMultilingualSTTProvider):
        async def transcribe_audio(self, audio_bytes: bytes, **kwargs):
            raise AudioProcessingError("Corrupt audio frame")

    failing = FailingSTTProvider()
    pcm_speech = make_sine_pcm16(duration_sec=1.1, amplitude=9000)

    with patch("app.routers.speech.get_stt_provider", return_value=failing):
        with client.websocket_connect("/ws/transcribe?language_mode=multilingual") as ws:
            ws.receive_json()  # ready

            ws.send_text("{bad json")
            err_json = ws.receive_json()
            assert err_json["type"] == "error"
            assert err_json["code"] == "invalid_control_message"

            ws.send_bytes(pcm_speech)
            err_audio = ws.receive_json()
            assert err_audio["type"] == "error"
            assert err_audio["code"] == "audio_processing_error"

        bad_wav_resp = client.post(
            "/api/transcribe/file",
            files={"file": ("bad.wav", b"not-a-valid-wav", "audio/wav")},
            data={"language_mode": "multilingual"},
        )
        assert bad_wav_resp.status_code == 422
        assert "Corrupt audio frame" in bad_wav_resp.json()["detail"]


def test_consecutive_websocket_sessions_have_unique_segment_ids(client: TestClient) -> None:
    mock_provider = MockMultilingualSTTProvider()
    pcm_speech = make_sine_pcm16(duration_sec=0.6, amplitude=9000)

    seen_ids: list[str] = []
    with patch("app.routers.speech.get_stt_provider", return_value=mock_provider):
        for _ in range(2):
            with client.websocket_connect("/ws/transcribe?language_mode=multilingual") as ws:
                ws.receive_json()  # ready
                ws.send_bytes(pcm_speech)
                ws.send_json({"type": "stop"})
                final_msg = ws.receive_json()
                assert final_msg["type"] == "final"
                seen_ids.append(final_msg["segment"]["id"])
                stopped = ws.receive_json()
                assert stopped["type"] == "stopped"

    assert len(set(seen_ids)) == 2
