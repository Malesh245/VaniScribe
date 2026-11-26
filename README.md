# VaniScribe — Multilingual Speech-to-Text Studio

A full-stack multilingual (**Hindi, English, and mixed Hindi-English / Hinglish**) Speech-to-Text web application powered locally by **Faster-Whisper** (`tiny`, `cpu`, `int8`), **Python + FastAPI**, **Vite + React JS**, and **PostgreSQL**, with zero external STT API keys required.

## Architecture & How Near-Real-Time Transcription Works

- **Primary & Only STT Engine: Local Faster-Whisper**
  - Configured with `model="tiny"`, `device="cpu"`, `compute_type="int8"`.
  - On first backend startup (`lifespan`), FastAPI warms up `FasterWhisperProvider` and automatically downloads the `tiny` model into the local Hugging Face cache if not yet present. Subsequent startups load directly from cache without re-downloading.
- **Audio Buffering & Chunk-Based WebSocket Inference**
  - Faster-Whisper does not perform native token-level streaming. To deliver **near-real-time** results, the frontend captures 16kHz mono PCM16 audio via Web Audio API and streams frames over `WS /ws/transcribe`.
  - The backend `RealtimeStreamingSession` buffers speech frames with a 250ms pre-roll and RMS energy VAD, runs chunk-based Faster-Whisper inference every ~900ms during active speech for `partial` previews, and commits finalized timestamped segments (`final`) when speech pauses.
- **Multilingual Hindi + English Support**
  - Supports **Auto Multilingual (`हिन्दी + English`)**, **Hinglish (Roman Script)**, **Hindi (`हिन्दी`)**, **English**, and **Any Language (Auto)** via language/prompt conditioning and Devanagari + Latin script detection (`hi-en`).
- **PostgreSQL Persistence & Full CRUD Dashboard**
  - Final transcripts are persisted in PostgreSQL (`transcriptions` table) and managed via full CRUD, search, language/sort filters, pin toggles, `.txt`/`.srt`/`.json` export, bulk delete, and browser Web Speech TTS playback.
- **Error Handling**
  - Handles browser microphone permission denials, hardware unavailability/mid-recording disconnects, malformed WebSocket control frames, audio decoding/inference errors, and unexpected WebSocket disconnections while preserving captured transcript segments.

---

## Project Structure

```text
TranscriptorApp/
├── backend/
│   ├── api/index.py                 # FastAPI ASGI entrypoint
│   ├── app/
│   │   ├── main.py                  # FastAPI lifespan (PostgreSQL init + Faster-Whisper warmup)
│   │   ├── config.py                # Pydantic settings (tiny / cpu / int8, PostgreSQL, VAD)
│   │   ├── database.py              # SQLAlchemy 2.0 + psycopg3
│   │   ├── models.py                # Transcription ORM model
│   │   ├── schemas.py               # Request/response DTOs
│   │   ├── routers/
│   │   │   ├── health.py            # /api/health, /api/capabilities
│   │   │   ├── transcriptions.py    # CRUD, search, bulk-delete, TXT/SRT/JSON export
│   │   │   └── speech.py            # /ws/transcribe, /api/transcribe/chunk, /api/transcribe/file, /api/tts
│   │   └── services/
│   │       ├── audio.py             # WAV encapsulation & PCM16 energy VAD
│   │       ├── streaming.py         # Audio-buffered chunk inference session
│   │       ├── tts.py               # Optional custom TTS hook (browser TTS by default)
│   │       └── stt/
│   │           ├── base.py          # STT contract & Hinglish prompt/script detection
│   │           ├── faster_whisper_provider.py  # Local Faster-Whisper (tiny, cpu, int8)
│   │           └── factory.py       # Faster-Whisper provider resolution & warmup
│   ├── tests/                       # Pytest suite
│   ├── requirements.txt             # Runtime dependencies (including faster-whisper)
│   ├── requirements-local.txt       # Runtime + test/lint tools
│   └── schema.sql                   # PostgreSQL schema reference
└── frontend/
    ├── src/
    │   ├── api/client.js            # REST + WebSocket client
    │   ├── hooks/
    │   │   ├── useRealtimeTranscriber.js  # Web Audio 16kHz capture, WS streaming & error handling
    │   │   └── useTextToSpeech.js
    │   ├── utils/
    │   │   ├── wavEncoder.js
    │   │   └── formatters.js
    │   └── components/
    │       ├── Header.jsx
    │       ├── LiveStudio.jsx
    │       ├── WaveformVisualizer.jsx
    │       ├── HistoryDashboard.jsx
    │       └── EditModal.jsx
    └── vite.config.js
```

---

## Running Locally

### 1. Start PostgreSQL
Using Docker (mapped to host port `5433` to avoid colliding with any local PostgreSQL on `5432`):
```bash
docker compose up -d postgres
```
Or create the database on a local PostgreSQL instance:
```sql
CREATE DATABASE transcriptor;
```

### 2. Start the FastAPI Backend
```bash
cd backend
cp .env.example .env
pip install -r requirements-local.txt
uvicorn app.main:app --reload --port 8000
```
On first startup, `faster-whisper` downloads the `tiny` model automatically into your local cache and reuses it on every subsequent startup.

### 3. Start the Vite + React JS Frontend
```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```
Open `http://localhost:5173`.

### 4. Run Tests
```bash
cd backend
python -m pytest -v
```

---

## Deploying to Vercel (Single Multi-Service Project)

The root [vercel.json](vercel.json) configures **Vercel Services** (`frontend/` with Vite and `backend/` with FastAPI via `backend/main.py`) on a single domain:

1. Import the repository at root `./` with **Application Preset: Services**.
2. In your Vercel project, go to **Storage → Create Database → Neon** (or Supabase) and connect it to the project. Vercel automatically injects `DATABASE_URL` / `POSTGRES_URL`.
3. Because Vercel Python serverless functions have a 250 MB bundle limit and do not allow persistent WebSockets, `backend/requirements.txt` omits local `faster-whisper` weights. On Vercel, speech capture works out-of-the-box via Browser Speech Recognition, or via HTTP WAV chunk streaming if you add optional remote Whisper environment variables (`WHISPER_API_BASE_URL`, `WHISPER_API_KEY`, `WHISPER_REMOTE_MODEL`).
4. Click **Deploy**.

