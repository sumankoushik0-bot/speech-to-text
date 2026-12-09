import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from . import crud, schemas
from .config import STT_PROVIDER
from .db import Base, SessionLocal, engine, get_db
from .stt import create_session
from .stt.base import SAMPLE_RATE

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("stt-app")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
FLUSH_TIMEOUT_S = 6  # max wait for the last final text after the user stops
QUIET_AFTER_STOP_S = 1.5


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    log.info("STT provider: %s", STT_PROVIDER)
    yield


app = FastAPI(title="Realtime Speech to Text", lifespan=lifespan)


# ---------- REST: CRUD for transcription history ----------

@app.get("/api/health")
def health():
    return {"status": "ok", "provider": STT_PROVIDER}


@app.get("/api/transcriptions", response_model=list[schemas.TranscriptionOut])
def list_items(q: str | None = None, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
               db: Session = Depends(get_db)):
    return crud.list_transcriptions(db, q, skip, limit)


@app.get("/api/transcriptions/{item_id}", response_model=schemas.TranscriptionOut)
def get_item(item_id: int, db: Session = Depends(get_db)):
    item = crud.get_transcription(db, item_id)
    if not item:
        raise HTTPException(404, "Transcription not found")
    return item


@app.post("/api/transcriptions", response_model=schemas.TranscriptionOut, status_code=201)
def create_item(data: schemas.TranscriptionCreate, db: Session = Depends(get_db)):
    return crud.create_transcription(db, data)


@app.put("/api/transcriptions/{item_id}", response_model=schemas.TranscriptionOut)
def update_item(item_id: int, data: schemas.TranscriptionUpdate, db: Session = Depends(get_db)):
    item = crud.get_transcription(db, item_id)
    if not item:
        raise HTTPException(404, "Transcription not found")
    return crud.update_transcription(db, item, data)


@app.delete("/api/transcriptions/{item_id}", status_code=204)
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = crud.get_transcription(db, item_id)
    if not item:
        raise HTTPException(404, "Transcription not found")
    crud.delete_transcription(db, item)


# ---------- WebSocket: real-time transcription ----------
# Protocol
#   client -> {"type": "start", "languages": ["hi-IN", "en-IN"], "title": "..."}
#   client -> binary frames of PCM16 mono 16 kHz audio (~100 ms each)
#   client -> {"type": "stop"}
#   server -> {"type": "ready"} | {"type": "interim", "text"} | {"type": "final", "text"}
#             | {"type": "saved", "item": {...}} | {"type": "error", "message"}

def _save(text: str, title: str | None, languages: list[str], audio_bytes: int):
    if not text.strip():
        return None
    title = title or f"Recording {datetime.now().strftime('%d %b %Y, %H:%M')}"
    with SessionLocal() as db:
        item = crud.create_transcription(db, schemas.TranscriptionCreate(
            title=title[:200],
            text=text.strip(),
            language=",".join(languages) or "auto",
            duration_seconds=round(audio_bytes / (SAMPLE_RATE * 2), 1),
        ))
        return schemas.TranscriptionOut.model_validate(item).model_dump(mode="json")


@app.websocket("/ws/transcribe")
async def transcribe(ws: WebSocket):
    await ws.accept()
    try:
        start = json.loads(await ws.receive_text())
    except (WebSocketDisconnect, ValueError):
        return
    if start.get("type") != "start":
        await ws.send_json({"type": "error", "message": "First message must be {type: 'start'}"})
        await ws.close()
        return

    languages = [code for code in start.get("languages", []) if isinstance(code, str)]
    title = start.get("title")
    finals: list[str] = []
    last_interim = ""
    audio_bytes = 0
    event_count = 0
    client_gone = False
    error_message = None

    try:
        async with create_session(languages) as stt:
            loop = asyncio.get_running_loop()
            last_event_at = loop.time()

            async def pump_results():
                nonlocal last_interim, last_event_at, event_count
                async for event in stt.events():
                    last_event_at = loop.time()
                    event_count += 1
                    log.info("STT %s: %s", event.kind, event.text)
                    if event.kind == "final":
                        finals.append(event.text.strip())
                        last_interim = ""
                    else:
                        last_interim = event.text
                    if not client_gone:
                        await ws.send_json({"type": event.kind, "text": event.text})

            reader = asyncio.create_task(pump_results())
            await ws.send_json({"type": "ready"})

            try:
                while True:
                    msg = await ws.receive()
                    if msg["type"] == "websocket.disconnect":
                        client_gone = True
                        break
                    if msg.get("bytes"):
                        audio_bytes += len(msg["bytes"])
                        await stt.send_audio(msg["bytes"])
                    elif msg.get("text") and json.loads(msg["text"]).get("type") == "stop":
                        break
            except WebSocketDisconnect:
                client_gone = True

            await stt.end_audio()
            # Wait for the last final segment: stop when the provider finishes, when
            # nothing is pending and it has been quiet for a moment, or on timeout.
            deadline = loop.time() + FLUSH_TIMEOUT_S
            stopped_at = loop.time()
            while not reader.done() and loop.time() < deadline:
                quiet = loop.time() - max(last_event_at, stopped_at) > QUIET_AFTER_STOP_S
                if quiet and not last_interim:
                    break
                await asyncio.sleep(0.2)
            if not reader.done():
                reader.cancel()
    except Exception as exc:  # provider/network errors
        log.exception("Transcription session failed")
        error_message = str(exc)
        if not client_gone:
            await ws.send_json({"type": "error", "message": f"Transcription failed: {exc}"})

    # Save whatever was transcribed, even if the client dropped mid-way.
    pending = last_interim.strip(" …")
    text = " ".join(finals + ([pending] if pending else []))
    saved = _save(text, title, languages, audio_bytes)
    stats = {"audio_seconds": round(audio_bytes / (SAMPLE_RATE * 2), 1), "events": event_count,
             "error": error_message}
    log.info("Session finished: %s", stats)
    if not client_gone:
        await ws.send_json({"type": "saved", "item": saved, "stats": stats})
        await ws.close()


# ---------- Frontend ----------

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")
