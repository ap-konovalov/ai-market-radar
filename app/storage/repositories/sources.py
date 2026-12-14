"""Читает и изменяет сайты, подключённые к проекту."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.storage.models import Source
from app.storage.models.enums import SourceType


class DuplicateSourceError(Exception):
    """Такой источник уже добавлен в этот project."""


def create_source(
    db: Session,
    *,
    project_id: uuid.UUID,
    source_type: SourceType,
    values: dict[str, Any],
) -> Source:
    """Добавляет источник. Повтор с тем же URL или external_id — DuplicateSourceError."""
    source = Source(project_id=project_id, source_type=source_type, **values)
    db.add(source)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateSourceError(str(exc.orig)) from exc
    db.refresh(source)
    return source


def get_source(db: Session, project_id: uuid.UUID, source_id: uuid.UUID) -> Source | None:
    """Источник внутри конкретного project; чужой id вернёт None."""
    return db.scalar(
        select(Source).where(
            Source.id == source_id,
            Source.project_id == project_id,
        )
    )


def list_sources(
    db: Session, project_id: uuid.UUID, source_type: SourceType | None = None
) -> list[Source]:
    """Источники проекта; необязательный фильтр по типу."""
    query = select(Source).where(Source.project_id == project_id)
    if source_type is not None:
        query = query.where(Source.source_type == source_type)
    return list(db.scalars(query.order_by(Source.created_at)).all())


def update_source(db: Session, source: Source, *, changes: dict[str, Any]) -> Source:
    """Меняет переданные поля источника."""
    for field, value in changes.items():
        setattr(source, field, value)
    db.commit()
    db.refresh(source)
    return source


def delete_source(db: Session, source: Source) -> None:
    """Удаляет источник вместе с его задачами, страницами и карточками."""
    db.delete(source)
    db.commit()
