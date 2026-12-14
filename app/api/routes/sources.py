"""Создаёт и изменяет сайты, с которых собираются данные."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.schemas.source import SourceCreate, SourceRead, SourceUpdate
from app.storage.db import get_db
from app.storage.models import Source
from app.storage.models.enums import SourceType
from app.storage.repositories import projects as projects_repo
from app.storage.repositories import sources as repo
from app.storage.repositories.sources import DuplicateSourceError

router = APIRouter(prefix="/api/v1/projects/{project_id}/sources", tags=["sources"])


def _ensure_project(db: Session, project_id: uuid.UUID) -> None:
    """404 до любых действий с источниками чужого или несуществующего проекта."""
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")


def _get_source_or_404(db: Session, project_id: uuid.UUID, source_id: uuid.UUID) -> Source:
    source = repo.get_source(db, project_id, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "источник не найден")
    return source


def _create(
    db: Session, project_id: uuid.UUID, source_type: SourceType, payload: SourceCreate
) -> Source:
    """Общая часть двух маршрутов добавления; тип источника задаёт вызывающий."""
    try:
        return repo.create_source(
            db,
            project_id=project_id,
            source_type=source_type,
            values=payload.model_dump(),
        )
    except DuplicateSourceError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "такой источник уже добавлен в этот project"
        ) from None


@router.post("/store", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def add_own_store(
    project_id: uuid.UUID, payload: SourceCreate, db: Session = Depends(get_db)
) -> Source:
    """Свой магазин — точка входа сценария (URL-first onboarding)."""
    _ensure_project(db, project_id)
    return _create(db, project_id, SourceType.OWN_STORE, payload)


@router.post("/competitors", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def add_competitor(
    project_id: uuid.UUID, payload: SourceCreate, db: Session = Depends(get_db)
) -> Source:
    """Сайт конкурента."""
    _ensure_project(db, project_id)
    return _create(db, project_id, SourceType.COMPETITOR_WEBSITE, payload)


@router.get("", response_model=list[SourceRead])
def list_sources(
    project_id: uuid.UUID,
    source_type: SourceType | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Source]:
    """Источники проекта с необязательным фильтром по типу."""
    _ensure_project(db, project_id)
    return repo.list_sources(db, project_id, source_type)


@router.get("/{source_id}", response_model=SourceRead)
def get_source(
    project_id: uuid.UUID, source_id: uuid.UUID, db: Session = Depends(get_db)
) -> Source:
    """Один источник; чужой id даёт 404, а не 403 — не подтверждаем существование."""
    return _get_source_or_404(db, project_id, source_id)


@router.patch("/{source_id}", response_model=SourceRead)
def update_source(
    project_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: SourceUpdate,
    db: Session = Depends(get_db),
) -> Source:
    """Меняет статусы и имя; адрес источника не меняется — это был бы другой источник."""
    source = _get_source_or_404(db, project_id, source_id)
    return repo.update_source(db, source, changes=payload.model_dump(exclude_unset=True))


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(
    project_id: uuid.UUID, source_id: uuid.UUID, db: Session = Depends(get_db)
) -> Response:
    """Удаляет источник вместе с собранными по нему данными."""
    source = _get_source_or_404(db, project_id, source_id)
    repo.delete_source(db, source)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
