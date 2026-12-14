"""Собирает данные со всех сайтов проекта и показывает состояние сбора."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.catalog.sync import ProjectSync, source_health, sync_project
from app.storage.db import get_db
from app.storage.repositories import projects as projects_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["sync"])


class SourceOutcomeRead(BaseModel):
    """Итог по одному источнику в ответе синхронизации."""

    source_id: uuid.UUID
    source_title: str
    source_role: str
    ok: bool
    pages_found: int
    listings_created: int
    listings_updated: int
    snapshots_created: int
    by_method: dict[str, int]
    error: str | None


class MatchingSummaryRead(BaseModel):
    """Итог сопоставления после сбора всех источников."""

    exact_groups: int
    comparable_groups: int
    similar_pairs: int
    confirmed: int
    suggested: int
    skipped_reviewed: int
    listings_linked: int
    by_relation: dict[str, int]
    error: str | None


class ProjectSyncRead(BaseModel):
    """Итог синхронизации всего проекта."""

    project_id: uuid.UUID
    failed_sources: int
    total_listings: int
    outcomes: list[SourceOutcomeRead]
    matching: MatchingSummaryRead | None


class SourceHealthRead(BaseModel):
    """Состояние источника: карточки, последняя синхронизация, последняя ошибка."""

    source_id: uuid.UUID
    source_title: str
    source_role: str
    status: str
    base_url: str | None
    path_scope: str
    listings: int
    last_sync_at: datetime | None
    last_job_status: str | None
    last_error: str | None


def _ensure_project(db: Session, project_id: uuid.UUID) -> None:
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")


@router.post("/sync", response_model=ProjectSyncRead)
def run_project_sync(project_id: uuid.UUID, db: Session = Depends(get_db)) -> ProjectSyncRead:
    """Обходит и собирает все источники проекта. Отказ одного не мешает остальным."""
    _ensure_project(db, project_id)
    result: ProjectSync = sync_project(db, project_id=project_id)
    matching = None
    if result.matching is not None:
        m = result.matching
        matching = MatchingSummaryRead(
            exact_groups=m.exact_groups,
            comparable_groups=m.comparable_groups,
            similar_pairs=m.similar_pairs,
            confirmed=m.confirmed,
            suggested=m.suggested,
            skipped_reviewed=m.skipped_reviewed,
            listings_linked=m.listings_linked,
            by_relation=m.by_relation,
            error=m.error,
        )
    return ProjectSyncRead(
        project_id=result.project_id,
        failed_sources=result.failed_sources,
        total_listings=result.total_listings,
        outcomes=[
            SourceOutcomeRead(
                source_id=outcome.source_id,
                source_title=outcome.source_title,
                source_role=outcome.source_role,
                ok=outcome.ok,
                pages_found=outcome.pages_found,
                listings_created=outcome.listings_created,
                listings_updated=outcome.listings_updated,
                snapshots_created=outcome.snapshots_created,
                by_method=outcome.by_method,
                error=outcome.error,
            )
            for outcome in result.outcomes
        ],
        matching=matching,
    )


@router.get("/source-health", response_model=list[SourceHealthRead])
def read_source_health(
    project_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[SourceHealthRead]:
    """Таблица мониторинга: жив ли источник, сколько карточек, чем закончился последний сбор."""
    _ensure_project(db, project_id)
    return [SourceHealthRead(**row) for row in source_health(db, project_id)]
