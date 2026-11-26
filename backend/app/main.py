"""FastAPI application factory with PostgreSQL initialization and Faster-Whisper warmup."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.database import init_db
from app.routers import health, speech, transcriptions
from app.services.stt.factory import preload_stt_model

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize PostgreSQL tables and warm up cached/auto-downloaded Faster-Whisper model."""
    init_db()
    settings = get_settings()
    if settings.preload_whisper_on_startup:
        try:
            loaded_model = await asyncio.to_thread(preload_stt_model, settings)
            if loaded_model:
                logger.info("Faster-Whisper startup warmup ready: model=%s", loaded_model)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Faster-Whisper startup preload deferred: %s", exc)
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Near-real-time multilingual (Hindi + English) Speech-to-Text service "
            "using local Faster-Whisper (tiny, cpu, int8), WebSocket audio buffering "
            "with chunk-based inference, and PostgreSQL."
        ),
        lifespan=lifespan,
    )

    origins = settings.cors_origins_list
    has_wildcard = "*" in origins
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if has_wildcard else origins,
        allow_credentials=not has_wildcard,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    application.include_router(health.router)
    application.include_router(transcriptions.router)
    application.include_router(speech.router)

    @application.exception_handler(OperationalError)
    async def database_error_handler(_request: Request, exc: OperationalError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={
                "detail": (
                    "PostgreSQL connection failed. Verify DATABASE_URL in backend/.env "
                    f"and ensure PostgreSQL is running. ({exc.orig})"
                )
            },
        )

    @application.get("/", tags=["System"])
    def root() -> dict[str, str]:
        return {
            "service": settings.app_name,
            "version": settings.app_version,
            "stt_provider": "faster-whisper",
            "whisper_model": settings.whisper_model,
            "docs": "/docs",
            "health": "/api/health",
            "capabilities": "/api/capabilities",
        }

    return application


app = create_app()
