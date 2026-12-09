"""Real-time transcription through the Gemini Live API (gemini-3.5-transcribe-live).

The browser streams PCM to our backend, and the backend relays it to Gemini over
a bidirectional WebSocket session. The API key never reaches the browser.
"""
from __future__ import annotations

import logging
from contextlib import AsyncExitStack
from typing import AsyncIterator

from google import genai
from google.genai import types

from ..config import GEMINI_API_KEY, GEMINI_API_VERSION, GEMINI_MODEL
from .base import SAMPLE_RATE, STTSession, TranscriptEvent

log = logging.getLogger(__name__)

# Common Hinglish / tech words to bias recognition toward the right spelling.
DEFAULT_VOCAB = ["Hinglish", "WhatsApp", "UPI", "Bangalore", "Bengaluru"]


class GeminiLiveSession(STTSession):
    def __init__(self, language_codes: list[str] | None = None):
        self.language_codes = language_codes or []  # empty = automatic language detection
        self._stack = AsyncExitStack()
        self._session = None

    async def __aenter__(self):
        if not GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is not set")
        http_options = types.HttpOptions(api_version=GEMINI_API_VERSION) if GEMINI_API_VERSION else None
        client = genai.Client(api_key=GEMINI_API_KEY, http_options=http_options)
        # The dedicated transcribe model returns text. General Live models are
        # often audio-only; with those we ignore the spoken reply and only use
        # the input transcription.
        modality = types.Modality.TEXT if "transcribe" in GEMINI_MODEL else types.Modality.AUDIO
        config = types.LiveConnectConfig(
            response_modalities=[modality],
            input_audio_transcription=types.AudioTranscriptionConfig(
                language_codes=self.language_codes,
                custom_vocabulary=DEFAULT_VOCAB if "transcribe" in GEMINI_MODEL else None,
            ),
        )
        self._session = await self._stack.enter_async_context(
            client.aio.live.connect(model=GEMINI_MODEL, config=config)
        )
        log.info("Gemini Live session opened (model=%s, langs=%s)", GEMINI_MODEL, self.language_codes)
        return self

    async def send_audio(self, pcm16: bytes) -> None:
        await self._session.send_realtime_input(
            audio=types.Blob(data=pcm16, mime_type=f"audio/pcm;rate={SAMPLE_RATE}")
        )

    async def end_audio(self) -> None:
        await self._session.send_realtime_input(audio_stream_end=True)

    async def events(self) -> AsyncIterator[TranscriptEvent]:
        # session.receive() returns after each turn, so keep re-entering it
        # until the connection closes.
        while True:
            got_any = False
            async for msg in self._session.receive():
                got_any = True
                if msg.go_away:
                    log.warning("Gemini is closing the session: %s", msg.go_away)
                sc = msg.server_content
                if not sc:
                    continue
                interim = getattr(sc, "interim_input_transcription", None)
                if interim and interim.text:
                    yield TranscriptEvent("interim", interim.text)
                final = sc.input_transcription
                if final and final.text:
                    yield TranscriptEvent("final", final.text)
            if not got_any:
                return

    async def close(self) -> None:
        await self._stack.aclose()
