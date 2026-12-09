"""Common interface for streaming speech-to-text providers.

A provider receives raw 16-bit PCM, 16 kHz, mono audio chunks and emits
TranscriptEvent objects: "interim" (partial, may change) and "final"
(committed text for a finished speech segment).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import AsyncIterator, Literal

SAMPLE_RATE = 16000


@dataclass
class TranscriptEvent:
    kind: Literal["interim", "final"]
    text: str


class STTSession(ABC):
    async def __aenter__(self) -> "STTSession":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    @abstractmethod
    async def send_audio(self, pcm16: bytes) -> None: ...

    @abstractmethod
    async def end_audio(self) -> None:
        """Signal that no more audio is coming so pending text is flushed."""

    @abstractmethod
    def events(self) -> AsyncIterator[TranscriptEvent]: ...

    async def close(self) -> None:
        return None
