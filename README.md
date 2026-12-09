# Bolo — Real-time Speech to Text (Hindi + English)

A web app where you speak — in Hindi, English, or a mix (Hinglish) — and see the words appear **as you talk**. Every recording is saved to PostgreSQL and shown in a history dashboard with full CRUD.

Built for the Procucev AI Tech Hiring Assignment 1 (Real-time Transcription).

**Live demo:** https://bolo-speech-to-text-4qcp.onrender.com

## Features

- **Real-time transcription**: partial (grey) text updates while you speak, then turns into final text when each phrase ends.
- **Multilingual / code-mixed speech**: Hindi + English, English, Hindi, or auto-detect.
- **History dashboard with CRUD**: create (record or type a note), read and search, update (edit title/text), delete.
- **Text-to-speech playback**: a "Listen" button reads any transcript aloud with the browser's built-in speech engine.
- **API key stays on the server**: the browser never talks to Gemini directly.

## Architecture

```
Browser (mic)                     FastAPI backend                      Gemini Live API
─────────────                     ───────────────                      ───────────────
AudioWorklet → 16 kHz PCM16  ──►  /ws/transcribe (WebSocket)  ──►  gemini-3.5-transcribe-live
  100 ms chunks                   relays audio, streams back    ◄──  interim + final transcripts
live text ◄── interim / final     saves the final text
                                        │
History UI ◄── REST /api/transcriptions ┴──► PostgreSQL (SQLAlchemy)
```

| Layer | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, WebSockets |
| Speech-to-text | Gemini Live API via `google-genai` 3.8 (`gemini-3.5-transcribe-live`) |
| Database | PostgreSQL (SQLite fallback for quick local runs), SQLAlchemy 2 |
| Frontend | Plain HTML/CSS/JS, AudioWorklet for mic capture |
| Deploy | Render (web service + free Postgres) via `render.yaml`, or Docker |

Two transcription modes, chosen with `STT_PROVIDER`:

- `gemini`: true streaming through the Gemini Live API, with partial words while you speak.
- `gemini-chunked`: fallback for keys without Live API access. Audio is sent every ~2.5 s to a regular Gemini model (`GEMINI_CHUNK_MODEL`), so text appears phrase by phrase.

Run `python check_gemini.py` to test your key; it prints the exact `.env` lines to use.

The speech provider sits behind a small interface (`app/stt/base.py`), so another engine can be added in one file, such as a self-hosted Whisper. A `mock` provider lets you run the app and tests without an API key.

## WebSocket protocol

```
client → {"type":"start","languages":["hi-IN","en-IN"],"title":"optional"}
client → binary frames: PCM16, mono, 16 kHz (~100 ms each)
client → {"type":"stop"}
server → {"type":"ready"} | {"type":"interim","text"} | {"type":"final","text"}
       | {"type":"saved","item":{...}} | {"type":"error","message"}
```

## REST API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/transcriptions?q=&skip=&limit=` | List / search history |
| GET | `/api/transcriptions/{id}` | Get one |
| POST | `/api/transcriptions` | Create |
| PUT | `/api/transcriptions/{id}` | Update title/text |
| DELETE | `/api/transcriptions/{id}` | Delete |
| GET | `/api/health` | Health + active provider |

Interactive docs at `/docs`.

## Run locally

```bash
git clone <repo-url> && cd speech-to-text
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env        # paste your Gemini key (free: https://aistudio.google.com/apikey)
                            # remove DATABASE_URL to use SQLite instead of Postgres
uvicorn app.main:app --reload
```

Open http://localhost:8000 and allow microphone access.

With Docker (includes Postgres): `GEMINI_API_KEY=... docker compose up --build`

Tests: `pytest`

## Deploy on Render

1. Push this repo to GitHub.
2. On Render: **New → Blueprint**, then pick the repo. It reads `render.yaml` and creates the web service and a free Postgres database.
3. Paste your `GEMINI_API_KEY` when asked, then deploy.

## Notes and limits

- One Gemini Live session lasts up to about 10 minutes, which is plenty for single recordings.
- Microphone access needs HTTPS (or localhost). Render provides HTTPS automatically.
- Render's free tier sleeps when idle, so the first load can take about 30 seconds.
