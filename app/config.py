import os

from dotenv import load_dotenv

load_dotenv()  # reads .env when running locally


def _normalize_db_url(url: str) -> str:
    # Render / Heroku / Neon hand out postgres:// URLs; SQLAlchemy + psycopg3 wants postgresql+psycopg://
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _normalize_db_url(os.getenv("DATABASE_URL", "sqlite:///./transcripts.db"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-transcribe-live")
# The Live WebSocket endpoint lives on v1beta; the SDK default version can 404 for Live.
GEMINI_API_VERSION = os.getenv("GEMINI_API_VERSION", "v1beta")
# Model for the fallback mode (STT_PROVIDER=gemini-chunked), which uses normal requests
GEMINI_CHUNK_MODEL = os.getenv("GEMINI_CHUNK_MODEL", "gemini-3.5-flash")
# "gemini" = Live API (true streaming), "gemini-chunked" = ~2.5 s chunks via normal
# requests (works with any key), "mock" = local testing without an API key
STT_PROVIDER = os.getenv("STT_PROVIDER", "gemini" if GEMINI_API_KEY else "mock")
