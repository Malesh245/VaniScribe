"""Health check and runtime capability discovery endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from app.config import get_settings
from app.database import check_db_health, ensure_db_ready
from app.schemas import CapabilitiesResponse
from app.services.stt.base import SUPPORTED_LANGUAGE_MODES
from app.services.stt.factory import describe_stt_runtime
from app.services.tts import is_tts_backend_configured

router = APIRouter(prefix="/api", tags=["System"])


@router.get("/health")
def health_check() -> dict:
    """Return service, database, and Whisper readiness status."""
    settings = get_settings()
    ensure_db_ready()
    db_ok, dialect, db_detail = check_db_health()
    stt_info = describe_stt_runtime(settings)
    return {
        "status": "ok" if db_ok else "degraded",
        "environment": settings.environment,
        "is_serverless": settings.is_serverless,
        "database": {
            "connected": db_ok,
            "dialect": dialect,
            "detail": db_detail,
        },
        "stt": stt_info,
    }


@router.get("/capabilities", response_model=CapabilitiesResponse)
def get_capabilities() -> CapabilitiesResponse:
    """Report supported real-time transport, Whisper model, and language modes."""
    settings = get_settings()
    ensure_db_ready()
    db_ok, dialect, _ = check_db_health()
    stt_info = describe_stt_runtime(settings)

    return CapabilitiesResponse(
        app_name=settings.app_name,
        version=settings.app_version,
        is_serverless=settings.is_serverless,
        websocket_supported=not settings.is_serverless,
        database_connected=db_ok,
        database_dialect=dialect,
        stt_available=stt_info["stt_available"],
        active_provider=stt_info["active_provider"],
        active_model=stt_info["active_model"],
        available_models=stt_info["available_models"],
        supported_language_modes=SUPPORTED_LANGUAGE_MODES,
        tts_backend_available=is_tts_backend_configured(settings),
        notice=stt_info["notice"],
    )
