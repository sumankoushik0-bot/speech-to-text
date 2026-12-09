"""Near-real-time fallback: transcribe short audio chunks with a regular Gemini model.

Use this when the Live API (WebSocket) is not available for your API key.
Every CHUNK_SECONDS of audio is wrapped as WAV and sent to generate_content;
each result is streamed back to the browser as soon as it arrives.
"""
from __future__ import annotations

import asyncio
import io
import logging
import wave
from typing import AsyncIterator

from google import genai
from google.genai import types

from ..config import GEMINI_API_KEY, GEMINI_CHUNK_MODEL
from .base import SAMPLE_RATE, STTSession, TranscriptEvent

log = logging.getLogger(__name__)
CHUNK_SECONDS = 2.5
CHUNK_BYTES = int(SAMPLE_RATE * 2 * CHUNK_SECONDS)
SILENCE_PEAK = 300  # int16 peak below this is treated as silence

PROMPT = (
    "Transcribe this speech exactly as spoken. It may mix Hindi and English (Hinglish). "
    "Write English words in English and Hindi words in Devanagari. "
    "Return only the transcript text. If there is no speech, return an empty response."
)


def _to_wav(pcm16: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm16)
    return buf.getvalue()


def _peak(pcm16: bytes) -> int:
    import array

    samples = array.array("h", pcm16[: len(pcm16) - len(pcm16) % 2])
    return max((abs(s) for s in samples), default=0)


class GeminiChunkedSession(STTSession):
    def __init__(self, language_codes: list[str] | None = None, client=None):
        self.language_codes = language_codes or []
        self._client = client
        self._buffer = bytearray()
        self._chunks: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._events: asyncio.Queue[TranscriptEvent | None] = asyncio.Queue()
        self._worker: asyncio.Task | None = None

    async def __aenter__(self):
        if self._client is None:
            if not GEMINI_API_KEY:
                raise RuntimeError("GEMINI_API_KEY is not set")
            self._client = genai.Client(api_key=GEMINI_API_KEY)
        self._worker = asyncio.create_task(self._run())
        return self

    async def send_audio(self, pcm16: bytes) -> None:
        self._buffer.extend(pcm16)
        if len(self._buffer) >= CHUNK_BYTES:
            await self._chunks.put(bytes(self._buffer))
            self._buffer.clear()

    async def end_audio(self) -> None:
        if self._buffer:
            await self._chunks.put(bytes(self._buffer))
            self._buffer.clear()
        await self._chunks.put(None)

    async def _transcribe(self, pcm16: bytes) -> str:
        if _peak(pcm16) < SILENCE_PEAK:
            return ""
        hint = f" Expected languages: {', '.join(self.language_codes)}." if self.language_codes else ""
        response = await self._client.aio.models.generate_content(
            model=GEMINI_CHUNK_MODEL,
            contents=[
                types.Part.from_bytes(data=_to_wav(pcm16), mime_type="audio/wav"),
                PROMPT + hint,
            ],
            config=types.GenerateContentConfig(temperature=0),
        )
        return (response.text or "").strip()

    async def _run(self):
        try:
            while (chunk := await self._chunks.get()) is not None:
                await self._events.put(TranscriptEvent("interim", "…"))
                text = await self._transcribe(chunk)
                if text:
                    await self._events.put(TranscriptEvent("final", text))
                else:
                    await self._events.put(TranscriptEvent("interim", ""))
        except Exception:
            log.exception("Chunk transcription failed")
            raise
        finally:
            await self._events.put(None)

    async def events(self) -> AsyncIterator[TranscriptEvent]:
        while (event := await self._events.get()) is not None:
            yield event
        if self._worker and self._worker.done() and self._worker.exception():
            raise self._worker.exception()

    async def close(self) -> None:
        if self._worker and not self._worker.done():
            self._worker.cancel()
