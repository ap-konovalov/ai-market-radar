"""Показывает пары похожих товаров и сохраняет решения пользователя."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.schemas.matching import (
    CategoryItem,
    MatchDecisionIn,
    MatchItem,
    MatchListResponse,
    ListingComparison,
)
from app.catalog.matching import match_project
from app.storage.db import get_db
from app.storage.models.enums import MatchRelation, MatchStatus
from app.storage.repositories import matching as matching_repo
from app.storage.repositories import projects as projects_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}/matches", tags=["matching"])


def _ensure_project(db: Session, project_id: uuid.UUID) -> None:
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")


def _to_item(entry: matching_repo.MatchEntry) -> MatchItem:
    return MatchItem(
        match_id=entry.match_id,
        relation=entry.relation,
        match_type=entry.match_type,
        status=entry.status,
        score=entry.score,
        explanation=entry.explanation,
        product_id=entry.product_id,
        listing_a_id=entry.listing_a_id,
        listing_a_title=entry.listing_a_title,
        listing_a_source=entry.listing_a_source,
        listing_a_role=entry.listing_a_role,
        listing_a_comparison=ListingComparison.model_validate(
            entry.listing_a_comparison.__dict__
        ),
        listing_b_id=entry.listing_b_id,
        listing_b_title=entry.listing_b_title,
        listing_b_source=entry.listing_b_source,
        listing_b_role=entry.listing_b_role,
        listing_b_comparison=ListingComparison.model_validate(
            entry.listing_b_comparison.__dict__
        ),
        reviewed_by=entry.reviewed_by,
        reviewed_at=entry.reviewed_at,
    )


@router.get("", response_model=MatchListResponse)
def read_matches(
    project_id: uuid.UUID,
    relation: MatchRelation | None = Query(default=None),
    status_filter: MatchStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> MatchListResponse:
    """Очередь пар сопоставления с фильтрами по отношению и статусу."""
    _ensure_project(db, project_id)
    entries = matching_repo.list_matches(
        db, project_id, relation=relation, status=status_filter, limit=limit
    )
    items = [_to_item(entry) for entry in entries]
    by_relation: dict[str, int] = {}
    by_status: dict[str, int] = {}
    for item in items:
        by_relation[item.relation.value] = by_relation.get(item.relation.value, 0) + 1
        by_status[item.status.value] = by_status.get(item.status.value, 0) + 1
    return MatchListResponse(
        project_id=project_id,
        total=len(items),
        by_relation=by_relation,
        by_status=by_status,
        items=items,
    )


@router.post("/run")
def run_matching(project_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, object]:
    """Пересобирает пары по уже собранному каталогу (без повторного обхода сайтов)."""
    _ensure_project(db, project_id)
    summary = match_project(db, project_id=project_id)
    return {
        "exact_groups": summary.exact_groups,
        "comparable_groups": summary.comparable_groups,
        "similar_pairs": summary.similar_pairs,
        "confirmed": summary.confirmed,
        "suggested": summary.suggested,
        "skipped_reviewed": summary.skipped_reviewed,
        "listings_linked": summary.listings_linked,
        "by_relation": summary.by_relation,
        "error": summary.error,
    }


@router.post("/{match_id}/decision", response_model=MatchItem)
def decide(
    project_id: uuid.UUID,
    match_id: uuid.UUID,
    payload: MatchDecisionIn,
    db: Session = Depends(get_db),
) -> MatchItem:
    """Подтверждает или отклоняет пару. Решение сохраняется и не переспрашивается."""
    _ensure_project(db, project_id)
    if payload.status not in {MatchStatus.CONFIRMED, MatchStatus.REJECTED}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "решение бывает confirmed или rejected",
        )
    match = matching_repo.get_match(db, project_id, match_id)
    if match is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "пара не найдена")
    matching_repo.decide_match(
        db, match, status=payload.status, reviewed_by=payload.reviewed_by
    )
    entry = matching_repo.get_match(db, project_id, match_id)
    info = matching_repo.pair_info(db, entry) if entry else None
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "пара не найдена")
    return _to_item(info)


@router.get("/categories", response_model=list[CategoryItem])
def read_categories(
    project_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[CategoryItem]:
    """Таксономия подкатегорий проекта."""
    _ensure_project(db, project_id)
    return [
        CategoryItem(category_id=category.id, slug=category.slug, name=category.name)
        for category in matching_repo.list_categories(db, project_id)
    ]
