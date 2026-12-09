from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import models, schemas


def list_transcriptions(db: Session, q: str | None = None, skip: int = 0, limit: int = 50):
    stmt = select(models.Transcription).order_by(models.Transcription.created_at.desc())
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(models.Transcription.title.ilike(like), models.Transcription.text.ilike(like)))
    return db.scalars(stmt.offset(skip).limit(limit)).all()


def get_transcription(db: Session, item_id: int):
    return db.get(models.Transcription, item_id)


def create_transcription(db: Session, data: schemas.TranscriptionCreate):
    item = models.Transcription(**data.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def update_transcription(db: Session, item: models.Transcription, data: schemas.TranscriptionUpdate):
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item


def delete_transcription(db: Session, item: models.Transcription):
    db.delete(item)
    db.commit()
