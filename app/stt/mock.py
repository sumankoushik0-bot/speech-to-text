"""Offline provider for tests and local UI work without an API key.

Every ~1 second of audio it emits a short Hinglish phrase, first word by word
as interim text, then as a final segment.
"""
from __future__ import annotations

import asyncio
from typing import AsyncIterator

from .base import SAMPLE_RATE, STTSession, TranscriptEvent

PHRASES = [
    "Hello, aaj ka meeting kitne baje hai?",
    "Please send the report by kal subah.",
    "Mujhe yeh feature bahut pasand aaya.",
]
BYTES_PER_SECOND = SAMPLE_RATE * 2


class MockSession(STTSession):
    def __init__(self, language_codes: list[str] | None = None):
        self._queue: asyncio.Queue[TranscriptEvent | None] = asyncio.Queue()
        self._buffered = 0
        self._count = 0

    async def send_audio(self, pcm16: bytes) -> None:
        self._buffered += len(pcm16)
        if self._buffered >= BYTES_PER_SECOND:
            self._buffered = 0
            phrase = PHRASES[self._count % len(PHRASES)]
            self._count += 1
            words = phrase.split()
            for i in range(1, len(words) + 1):
                await self._queue.put(TranscriptEvent("interim", " ".join(words[:i])))
            await self._queue.put(TranscriptEvent("final", phrase))

    async def end_audio(self) -> None:
        await self._queue.put(None)

    async def events(self) -> AsyncIterator[TranscriptEvent]:
        while True:
            event = await self._queue.get()
            if event is None:
                return
            yield event
