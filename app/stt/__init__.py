from ..config import STT_PROVIDER
from .base import STTSession, TranscriptEvent


def create_session(language_codes: list[str] | None = None) -> STTSession:
    if STT_PROVIDER == "gemini":
        from .gemini_live import GeminiLiveSession

        return GeminiLiveSession(language_codes)
    if STT_PROVIDER == "gemini-chunked":
        from .gemini_chunked import GeminiChunkedSession

        return GeminiChunkedSession(language_codes)
    from .mock import MockSession

    return MockSession(language_codes)


__all__ = ["create_session", "STTSession", "TranscriptEvent"]
