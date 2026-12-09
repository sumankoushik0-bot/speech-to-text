import os

os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["STT_PROVIDER"] = "mock"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)


def test_crud_roundtrip(client):
    r = client.post("/api/transcriptions", json={"title": "Note", "text": "Kal milte hain at 5 pm"})
    assert r.status_code == 201
    item = r.json()

    assert client.get(f"/api/transcriptions/{item['id']}").json()["text"] == "Kal milte hain at 5 pm"
    assert len(client.get("/api/transcriptions").json()) == 1
    assert len(client.get("/api/transcriptions?q=milte").json()) == 1
    assert client.get("/api/transcriptions?q=nothing").json() == []

    r = client.put(f"/api/transcriptions/{item['id']}", json={"title": "Edited"})
    assert r.json()["title"] == "Edited"
    assert r.json()["text"] == "Kal milte hain at 5 pm"

    assert client.delete(f"/api/transcriptions/{item['id']}").status_code == 204
    assert client.get(f"/api/transcriptions/{item['id']}").status_code == 404


def test_validation(client):
    assert client.post("/api/transcriptions", json={"text": ""}).status_code == 422
    assert client.put("/api/transcriptions/999", json={"title": "x"}).status_code == 404


def test_realtime_websocket_saves_transcript(client):
    one_second_pcm = b"\x00\x00" * 16000
    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "start", "languages": ["hi-IN", "en-IN"], "title": "Live test"})
        assert ws.receive_json() == {"type": "ready"}
        for i in range(10):  # 10 x 100 ms
            ws.send_bytes(one_second_pcm[i * 3200:(i + 1) * 3200])
        ws.send_json({"type": "stop"})

        messages = []
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] == "saved":
                break

    kinds = [m["type"] for m in messages]
    assert "interim" in kinds and "final" in kinds
    saved = messages[-1]["item"]
    assert saved["title"] == "Live test"
    assert saved["language"] == "hi-IN,en-IN"
    assert saved["duration_seconds"] == 1.0
    assert "meeting" in saved["text"]
    assert client.get("/api/transcriptions").json()[0]["id"] == saved["id"]


def test_websocket_requires_start(client):
    with client.websocket_connect("/ws/transcribe") as ws:
        ws.send_json({"type": "hello"})
        assert ws.receive_json()["type"] == "error"


def test_chunked_provider_with_fake_client():
    import asyncio
    import struct

    from app.stt.gemini_chunked import CHUNK_BYTES, GeminiChunkedSession

    class FakeModels:
        calls = 0

        async def generate_content(self, model, contents, config):
            FakeModels.calls += 1
            assert contents[0].inline_data.mime_type == "audio/wav"
            return type("R", (), {"text": f"chunk {FakeModels.calls} bolo"})()

    fake = type("C", (), {"aio": type("A", (), {"models": FakeModels()})()})()
    loud = struct.pack("<h", 5000) * (CHUNK_BYTES // 2)
    silent = b"\x00\x00" * 8000

    async def run():
        out = []
        async with GeminiChunkedSession(["hi-IN"], client=fake) as s:
            async def reader():
                async for ev in s.events():
                    out.append(ev)
            r = asyncio.create_task(reader())
            await s.send_audio(loud)      # full chunk -> transcribed
            await s.send_audio(silent)    # leftover silent -> skipped
            await s.end_audio()
            await r
        return out

    events = asyncio.run(run())
    finals = [e.text for e in events if e.kind == "final"]
    assert finals == ["chunk 1 bolo"]
    assert FakeModels.calls == 1
