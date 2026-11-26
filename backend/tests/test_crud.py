"""Tests for Transcription CRUD, multilingual search, filtering, and export routes."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_transcription_crud_lifecycle(client: TestClient) -> None:
    # Create multilingual Hindi + English transcription without explicit title
    create_resp = client.post(
        "/api/transcriptions",
        json={
            "text": "नमस्ते team आज का deployment ready है और tests pass हो गए",
            "detected_language": "hi-en",
            "language_mode": "multilingual",
            "provider": "faster-whisper",
            "model_name": "tiny",
            "source_type": "live_ws",
            "duration_seconds": 4.2,
            "tags": ["Deployment", "Hinglish", "deployment"],
            "segments": [
                {"id": "1", "start": 0.0, "end": 4.2, "text": "नमस्ते team आज का deployment ready है", "language": "hi-en"}
            ],
            "notes": "Sprint standup check",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    record_id = created["id"]
    assert created["word_count"] == 12
    assert created["tags"] == ["deployment", "hinglish"]
    assert created["title"].startswith("नमस्ते team")

    # Read single
    get_resp = client.get(f"/api/transcriptions/{record_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["notes"] == "Sprint standup check"

    # List + Search Devanagari & English
    search_hi = client.get("/api/transcriptions", params={"q": "नमस्ते"})
    assert search_hi.status_code == 200
    assert search_hi.json()["total"] == 1
    assert search_hi.json()["stats"]["total_words"] == 12

    search_en = client.get("/api/transcriptions", params={"q": "deployment", "language": "hi-en"})
    assert search_en.status_code == 200
    assert search_en.json()["total"] == 1

    # Update (PATCH)
    patch_resp = client.patch(
        f"/api/transcriptions/{record_id}",
        json={
            "title": "Standup Hinglish Summary",
            "text": "Updated transcript text with fewer words",
            "is_pinned": True,
            "tags": ["updated", "summary"],
        },
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.json()
    assert updated["title"] == "Standup Hinglish Summary"
    assert updated["word_count"] == 6
    assert updated["is_pinned"] is True
    assert updated["tags"] == ["updated", "summary"]

    # Export TXT, SRT, JSON
    for fmt, expected_ct in [("txt", "text/plain"), ("srt", "application/x-subrip"), ("json", "application/json")]:
        exp_resp = client.get(f"/api/transcriptions/{record_id}/export", params={"format": fmt})
        assert exp_resp.status_code == 200
        assert expected_ct in exp_resp.headers["content-type"]

    # Delete
    del_resp = client.delete(f"/api/transcriptions/{record_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    # Verify 404 after delete
    missing = client.get(f"/api/transcriptions/{record_id}")
    assert missing.status_code == 404


def test_bulk_delete_and_validation(client: TestClient) -> None:
    bad_resp = client.post("/api/transcriptions", json={"text": "   "})
    assert bad_resp.status_code == 422

    ids = []
    for idx in range(3):
        resp = client.post(
            "/api/transcriptions",
            json={
                "title": f"Entry {idx}",
                "text": f"Sample sentence number {idx}",
                "detected_language": "en",
                "source_type": "manual",
            },
        )
        assert resp.status_code == 201
        ids.append(resp.json()["id"])

    bulk_resp = client.post("/api/transcriptions/bulk-delete", json={"ids": ids[:2]})
    assert bulk_resp.status_code == 200
    assert bulk_resp.json()["deleted_count"] == 2

    remaining = client.get("/api/transcriptions")
    assert remaining.status_code == 200
    assert remaining.json()["total"] == 1
