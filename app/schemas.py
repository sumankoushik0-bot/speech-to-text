from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TranscriptionCreate(BaseModel):
    title: str = Field(default="Untitled", max_length=200)
    text: str = Field(min_length=1)
    language: str = "auto"
    duration_seconds: float = 0.0


class TranscriptionUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    text: str | None = Field(default=None, min_length=1)


class TranscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    text: str
    language: str
    duration_seconds: float
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def assume_utc(cls, value: datetime) -> datetime:
        # SQLite drops the timezone; values are stored in UTC, so mark them as UTC
        # so the browser converts them to the viewer's local time.
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
