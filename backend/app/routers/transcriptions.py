"""Full CRUD, search, filtering, analytics, and export endpoints for transcriptions."""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Transcription, utc_now
from app.schemas import (
    BulkDeleteRequest,
    TranscriptionCreate,
    TranscriptionListResponse,
    TranscriptionRead,
    TranscriptionStats,
    TranscriptionUpdate,
)

DbSession = Annotated[Session, Depends(get_db)]

router = APIRouter(prefix="/api/transcriptions", tags=["Transcriptions"])


def _compute_word_count(text: str) -> int:
    return len([tok for tok in text.strip().split() if tok])


def _auto_title_from_text(text: str) -> str:
    words = [tok for tok in text.strip().split() if tok]
    if not words:
        return "Untitled Transcription"
    snippet = " ".join(words[:7])
    return f"{snippet}..." if len(words) > 7 else snippet


def _format_srt_timestamp(seconds: float) -> str:
    total_ms = max(0, round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _build_srt(record: Transcription) -> str:
    segments = record.segments or []
    if not segments:
        end_sec = max(1.0, float(record.duration_seconds or 3.0))
        return f"1\n00:00:00,000 --> {_format_srt_timestamp(end_sec)}\n{record.text}\n"

    blocks: list[str] = []
    for idx, seg in enumerate(segments, start=1):
        start = float(seg.get("start", 0.0))
        end = max(start + 0.4, float(seg.get("end", start + 1.0)))
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        blocks.append(f"{idx}\n{_format_srt_timestamp(start)} --> {_format_srt_timestamp(end)}\n{text}")
    return "\n\n".join(blocks) + "\n" if blocks else ""


def _compute_stats(db: Session) -> TranscriptionStats:
    rows = db.execute(
        select(
            Transcription.word_count,
            Transcription.duration_seconds,
            Transcription.is_pinned,
            Transcription.detected_language,
        )
    ).all()

    languages: dict[str, int] = {}
    total_words = 0
    total_duration = 0.0
    pinned_count = 0

    for word_count, duration, is_pinned, lang in rows:
        total_words += int(word_count or 0)
        total_duration += float(duration or 0.0)
        if is_pinned:
            pinned_count += 1
        key = lang or "unknown"
        languages[key] = languages.get(key, 0) + 1

    return TranscriptionStats(
        total_count=len(rows),
        total_words=total_words,
        total_duration_seconds=round(total_duration, 2),
        pinned_count=pinned_count,
        languages=languages,
    )


@router.post("", response_model=TranscriptionRead, status_code=status.HTTP_201_CREATED)
def create_transcription(
    payload: TranscriptionCreate,
    db: DbSession,
) -> Transcription:
    """Create and persist a new transcription record."""
    title = (payload.title or "").strip() or _auto_title_from_text(payload.text)
    record = Transcription(
        title=title,
        text=payload.text,
        detected_language=payload.detected_language,
        language_mode=payload.language_mode,
        provider=payload.provider,
        model_name=payload.model_name,
        source_type=payload.source_type,
        duration_seconds=round(float(payload.duration_seconds), 2),
        word_count=_compute_word_count(payload.text),
        tags=payload.tags,
        segments=[seg.model_dump() for seg in payload.segments],
        notes=payload.notes.strip(),
        is_pinned=payload.is_pinned,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


@router.get("", response_model=TranscriptionListResponse)
def list_transcriptions(
    db: DbSession,
    q: str | None = Query(default=None, description="Search title, text, or notes"),
    language: str | None = Query(default=None, description="Filter by detected language"),
    source_type: str | None = Query(default=None, description="Filter by capture source"),
    tag: str | None = Query(default=None, description="Filter by tag"),
    pinned_only: bool = Query(default=False),
    sort: Literal["newest", "oldest", "pinned", "longest"] = Query(default="pinned"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> TranscriptionListResponse:
    """List saved transcriptions with search, filtering, sorting, pagination, and stats."""
    stmt = select(Transcription)

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Transcription.title.ilike(pattern),
                Transcription.text.ilike(pattern),
                Transcription.notes.ilike(pattern),
            )
        )

    if language and language != "all":
        if language == "hi-en":
            stmt = stmt.where(Transcription.detected_language.in_(["hi-en", "multilingual"]))
        else:
            stmt = stmt.where(Transcription.detected_language == language)

    if source_type and source_type != "all":
        stmt = stmt.where(Transcription.source_type == source_type)

    if pinned_only:
        stmt = stmt.where(Transcription.is_pinned.is_(True))

    if sort == "oldest":
        stmt = stmt.order_by(Transcription.created_at.asc())
    elif sort == "newest":
        stmt = stmt.order_by(desc(Transcription.created_at))
    elif sort == "longest":
        stmt = stmt.order_by(desc(Transcription.word_count), desc(Transcription.created_at))
    else:
        stmt = stmt.order_by(desc(Transcription.is_pinned), desc(Transcription.created_at))

    rows = list(db.scalars(stmt).all())

    if tag and tag.strip():
        target_tag = tag.strip().lower()
        rows = [row for row in rows if target_tag in [t.lower() for t in (row.tags or [])]]

    total = len(rows)
    page_items = rows[offset : offset + limit]

    return TranscriptionListResponse(
        items=[TranscriptionRead.model_validate(item) for item in page_items],
        total=total,
        limit=limit,
        offset=offset,
        stats=_compute_stats(db),
    )


@router.get("/{transcription_id}", response_model=TranscriptionRead)
def get_transcription(
    transcription_id: str,
    db: DbSession,
) -> Transcription:
    """Retrieve a single transcription record by ID."""
    record = db.get(Transcription, transcription_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Transcription not found.")
    return record


@router.patch("/{transcription_id}", response_model=TranscriptionRead)
def update_transcription(
    transcription_id: str,
    payload: TranscriptionUpdate,
    db: DbSession,
) -> Transcription:
    """Update title, transcript text, language, tags, notes, or pin status."""
    record = db.get(Transcription, transcription_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Transcription not found.")

    update_data = payload.model_dump(exclude_unset=True)
    if "title" in update_data and update_data["title"] is not None:
        cleaned_title = update_data["title"].strip()
        record.title = cleaned_title or _auto_title_from_text(record.text)

    if "text" in update_data and update_data["text"] is not None:
        record.text = update_data["text"]
        record.word_count = _compute_word_count(record.text)

    if "detected_language" in update_data and update_data["detected_language"] is not None:
        record.detected_language = update_data["detected_language"]

    if "language_mode" in update_data and update_data["language_mode"] is not None:
        record.language_mode = update_data["language_mode"]

    if "tags" in update_data and update_data["tags"] is not None:
        record.tags = update_data["tags"]

    if "segments" in update_data and update_data["segments"] is not None:
        record.segments = update_data["segments"]

    if "notes" in update_data and update_data["notes"] is not None:
        record.notes = update_data["notes"].strip()

    if "is_pinned" in update_data and update_data["is_pinned"] is not None:
        record.is_pinned = update_data["is_pinned"]

    record.updated_at = utc_now()
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


@router.delete("/{transcription_id}")
def delete_transcription(
    transcription_id: str,
    db: DbSession,
) -> dict:
    """Delete a transcription record by ID."""
    record = db.get(Transcription, transcription_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Transcription not found.")

    db.delete(record)
    db.commit()
    return {"deleted": True, "id": transcription_id}


@router.post("/bulk-delete")
def bulk_delete_transcriptions(
    payload: BulkDeleteRequest,
    db: DbSession,
) -> dict:
    """Delete multiple transcription records in a single transaction."""
    records = list(
        db.scalars(select(Transcription).where(Transcription.id.in_(payload.ids))).all()
    )
    for record in records:
        db.delete(record)
    db.commit()
    return {"deleted_count": len(records), "ids": [r.id for r in records]}


@router.get("/{transcription_id}/export")
def export_transcription(
    transcription_id: str,
    db: DbSession,
    format: Literal["txt", "srt", "json"] = Query(default="txt"),
) -> Response:
    """Download a transcription as TXT, SRT subtitles, or JSON."""
    record = db.get(Transcription, transcription_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Transcription not found.")

    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", record.title).strip("-").lower() or "transcript"
    safe_slug = safe_slug[:48]

    if format == "json":
        data = TranscriptionRead.model_validate(record).model_dump(mode="json")
        return Response(
            content=json.dumps(data, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe_slug}.json"'},
        )

    if format == "srt":
        return Response(
            content=_build_srt(record),
            media_type="application/x-subrip; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe_slug}.srt"'},
        )

    txt_content = (
        f"Title: {record.title}\n"
        f"Language: {record.detected_language}\n"
        f"Provider: {record.provider} ({record.model_name})\n"
        f"Duration: {record.duration_seconds}s | Words: {record.word_count}\n"
        f"Created: {record.created_at.isoformat()}\n"
        + (f"Tags: {', '.join(record.tags)}\n" if record.tags else "")
        + (f"Notes: {record.notes}\n" if record.notes else "")
        + "\n---\n\n"
        + record.text
        + "\n"
    )
    return Response(
        content=txt_content,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_slug}.txt"'},
    )
