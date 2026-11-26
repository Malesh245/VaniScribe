"""Vercel Python Serverless entrypoint exposing the FastAPI `app` instance."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure `backend/` is importable when Vercel invokes `api/index.py` from project root.
BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app  # noqa: F401
