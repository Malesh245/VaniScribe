"""WebSocket buffered audio streaming, chunk transcription, file upload, and TTS routes."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Transcription
from app.schemas import ChunkTranscriptionResponse, TranscriptionRead, TTSRequest
from app.services.audio import inspect_audio_payload
from app.services.streaming import BufferedInferenceJob, RealtimeStreamingSession
from app.services.stt.factory import get_stt_provider
from app.services.stt.faster_whisper_provider import AudioProcessingError
from app.services.tts import TTSNotConfiguredError, synthesize_speech

logger = logging.getLogger(__name__)

DbSession = Annotated[Session, Depends(get_db)]

router = APIRouter(tags=["Speech"])


async def _safe_send_json(websocket: WebSocket, payload: dict) -> bool:
    """Send JSON over WebSocket without raising if client already disconnected."""
    try:
        await websocket.send_json(payload)
        return True
    except Exception:  # noqa: BLE001
        return False


@router.websocket("/ws/transcribe")
async def websocket_transcribe(
    websocket: WebSocket,
    language_mode: str = Query(default="multilingual"),
    model: str | None = Query(default=None),
) -> None:
    """WebSocket audio stream backed by non-blocking buffered Faster-Whisper inference."""
    await websocket.accept()
    settings = get_settings()
    provider = get_stt_provider(settings=settings)

    if provider is None:
        await _safe_send_json(
            websocket,
            {
                "type": "error",
                "code": "stt_unavailable",
                "message": "Faster-Whisper is not available in the backend environment.",
            },
        )
        await websocket.close(code=1011)
        return

    session = RealtimeStreamingSession(
        provider=provider,
        settings=settings,
        language_mode=language_mode,
        model_override=model,
    )

    if not await _safe_send_json(
        websocket,
        {
            "type": "ready",
            "provider": provider.provider_name,
            "model_name": model or provider.active_model,
            "language_mode": language_mode,
            "sample_rate": settings.stream_sample_rate,
        },
    ):
        return

    final_queue: asyncio.Queue[BufferedInferenceJob | None] = asyncio.Queue()
    latest_partial_job: BufferedInferenceJob | None = None
    partial_wakeup = asyncio.Event()
    stop_workers = False

    async def final_worker() -> None:
        while True:
            job = await final_queue.get()
            if job is None:
                final_queue.task_done()
                break
            try:
                event = await session.execute_job(job)
                if event is not None:
                    await _safe_send_json(websocket, event)
            except AudioProcessingError as exc:
                logger.warning("Final audio chunk processing error: %s", exc)
                await _safe_send_json(
                    websocket,
                    {
                        "type": "error",
                        "code": "audio_processing_error",
                        "message": str(exc),
                    },
                )
            finally:
                final_queue.task_done()

    async def partial_worker() -> None:
        nonlocal latest_partial_job
        while not stop_workers:
            await partial_wakeup.wait()
            partial_wakeup.clear()
            while latest_partial_job is not None and not stop_workers:
                job = latest_partial_job
                latest_partial_job = None
                try:
                    event = await session.execute_job(job)
                    if event is not None and not stop_workers:
                        await _safe_send_json(websocket, event)
                except AudioProcessingError as exc:
                    logger.warning("Partial audio chunk processing error: %s", exc)
                    await _safe_send_json(
                        websocket,
                        {
                            "type": "error",
                            "code": "audio_processing_error",
                            "message": str(exc),
                        },
                    )

    final_task = asyncio.create_task(final_worker())
    partial_task = asyncio.create_task(partial_worker())

    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break

            raw_bytes = message.get("bytes")
            if raw_bytes is not None:
                jobs = session.feed_pcm_chunk(raw_bytes)
                for job in jobs:
                    if job.is_partial:
                        latest_partial_job = job
                        partial_wakeup.set()
                    else:
                        latest_partial_job = None
                        await final_queue.put(job)
                continue

            raw_text = message.get("text")
            if raw_text:
                try:
                    control = json.loads(raw_text)
                except json.JSONDecodeError:
                    await _safe_send_json(
                        websocket,
                        {
                            "type": "error",
                            "code": "invalid_control_message",
                            "message": "Malformed JSON control message received.",
                        },
                    )
                    continue

                action = control.get("type")
                if action == "config":
                    session.update_config(
                        language_mode=control.get("language_mode"),
                        model_override=control.get("model"),
                    )
                    await _safe_send_json(
                        websocket,
                        {
                            "type": "configured",
                            "language_mode": session.language_mode,
                            "model_name": session.model_override or provider.active_model,
                        },
                    )
                elif action == "commit":
                    latest_partial_job = None
                    final_job = session.pop_final_job()
                    if final_job is not None:
                        await final_queue.put(final_job)
                elif action == "stop":
                    latest_partial_job = None
                    final_job = session.pop_final_job()
                    if final_job is not None:
                        await final_queue.put(final_job)
                    await final_queue.put(None)
                    await final_task
                    await _safe_send_json(websocket, {"type": "stopped"})
                    break
                elif action == "ping":
                    await _safe_send_json(websocket, {"type": "pong"})
    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected during transcription session.")
    except Exception as exc:
        logger.exception("Unexpected WebSocket transcription error")
        await _safe_send_json(
            websocket,
            {
                "type": "error",
                "code": "websocket_internal_error",
                "message": str(exc),
            },
        )
    finally:
        stop_workers = True
        partial_wakeup.set()
        if not final_task.done():
            await final_queue.put(None)
            with contextlib.suppress(Exception):
                await final_task
        partial_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await partial_task
        session._reset_utterance_state()


@router.post("/api/transcribe/chunk", response_model=ChunkTranscriptionResponse)
async def transcribe_http_chunk(
    file: Annotated[UploadFile, File(...)],
    language_mode: Annotated[str, Form()] = "multilingual",
    is_final: Annotated[bool, Form()] = False,
    context_prompt: Annotated[str, Form()] = "",
    model: Annotated[str | None, Form()] = None,
) -> ChunkTranscriptionResponse:
    """Transcribe a buffered audio chunk via HTTP using local Faster-Whisper."""
    settings = get_settings()
    provider = get_stt_provider(settings=settings)
    if provider is None:
        raise HTTPException(
            status_code=503,
            detail="Faster-Whisper is not available in this Python environment.",
        )

    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio chunk payload is empty.")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(audio_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail="Audio chunk exceeds maximum size limit.")

    filename = file.filename or "chunk.wav"
    inspection = inspect_audio_payload(
        audio_bytes,
        filename=filename,
        rms_threshold=settings.vad_rms_threshold * 0.75,
    )

    if inspection.is_wav and not inspection.has_speech:
        return ChunkTranscriptionResponse(
            text="",
            detected_language=language_mode,
            duration_seconds=round(inspection.duration_seconds, 2),
            is_final=is_final,
            skipped_silence=True,
            provider=provider.provider_name,
            model_name=model or provider.active_model,
            segments=[],
        )

    try:
        result = await provider.transcribe_audio(
            audio_bytes,
            filename=filename,
            language_mode=language_mode,
            context_prompt=context_prompt or None,
            is_partial=not is_final,
            model_override=model or None,
        )
    except AudioProcessingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return ChunkTranscriptionResponse(
        text=result.text,
        detected_language=result.detected_language,
        duration_seconds=result.duration_seconds or round(inspection.duration_seconds, 2),
        is_final=is_final,
        skipped_silence=False,
        provider=result.provider,
        model_name=result.model_name,
        segments=result.segments,
    )


@router.post("/api/transcribe/file")
async def transcribe_uploaded_file(
    file: Annotated[UploadFile, File(...)],
    db: DbSession,
    language_mode: Annotated[str, Form()] = "multilingual",
    title: Annotated[str, Form()] = "",
    save_to_db: Annotated[bool, Form()] = True,
    tags: Annotated[str, Form()] = "",
    model: Annotated[str | None, Form()] = None,
) -> dict:
    """Transcribe an uploaded audio file with Faster-Whisper and optionally save to PostgreSQL."""
    settings = get_settings()
    provider = get_stt_provider(settings=settings)
    if provider is None:
        raise HTTPException(
            status_code=503,
            detail="Faster-Whisper is not available in this Python environment.",
        )

    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(audio_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Audio file exceeds {settings.max_upload_mb} MB upload limit.",
        )

    filename = file.filename or "recording.wav"
    try:
        result = await provider.transcribe_audio(
            audio_bytes,
            filename=filename,
            language_mode=language_mode,
            is_partial=False,
            model_override=model or None,
        )
    except AudioProcessingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    saved_record = None
    if save_to_db and result.text:
        parsed_tags = [t.strip().lower() for t in tags.split(",") if t.strip()][:15]
        words = [tok for tok in result.text.split() if tok]
        resolved_title = title.strip() or filename.rsplit(".", 1)[0] or "Uploaded Audio"
        record = Transcription(
            title=resolved_title[:255],
            text=result.text,
            detected_language=result.detected_language,
            language_mode=language_mode,
            provider=result.provider,
            model_name=result.model_name,
            source_type="file_upload",
            duration_seconds=result.duration_seconds,
            word_count=len(words),
            tags=parsed_tags,
            segments=[seg.model_dump() for seg in result.segments],
            notes="",
            is_pinned=False,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        saved_record = TranscriptionRead.model_validate(record).model_dump(mode="json")

    return {
        "text": result.text,
        "detected_language": result.detected_language,
        "duration_seconds": result.duration_seconds,
        "provider": result.provider,
        "model_name": result.model_name,
        "segments": [seg.model_dump() for seg in result.segments],
        "saved_record": saved_record,
    }


@router.post("/api/tts")
async def text_to_speech(payload: TTSRequest) -> Response:
    """Optional backend Text-to-Speech endpoint (uses custom TTS_API_URL if configured)."""
    settings = get_settings()
    try:
        audio_bytes, content_type = await synthesize_speech(
            payload.text,
            payload.language,
            settings,
        )
        return Response(content=audio_bytes, media_type=content_type)
    except TTSNotConfiguredError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
