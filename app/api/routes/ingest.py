"""Запускает сбор данных с выбранного сайта."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.catalog.ingest import IngestSummary, ingest_source
from app.storage.db import get_db
from app.storage.repositories import projects as projects_repo
from app.storage.repositories import sources as sources_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}/sources/{source_id}", tags=["ingest"])


class IngestRequest(BaseModel):
    """Список страниц. Пусто — берём sitemap источника."""

    urls: list[str] | None = Field(default=None, max_length=50)


@router.post("/ingest", response_model=IngestSummary)
def ingest(
    project_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: IngestRequest,
    db: Session = Depends(get_db),
) -> IngestSummary:
    """Скачивает страницы источника и сохраняет карточки и цены."""
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")
    source = sources_repo.get_source(db, project_id, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "источник не найден")
    return ingest_source(db, project_id=project_id, source=source, urls=payload.urls)
