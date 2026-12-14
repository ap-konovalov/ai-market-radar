"""Возвращает сравнение цен и историю изменения цены товара."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.analytics.benchmark import build_benchmark, listing_history
from app.api.schemas.analytics import BenchmarkReport, ListingHistoryResponse
from app.core.config import get_settings
from app.storage.db import get_db
from app.storage.repositories import catalog as catalog_repo
from app.storage.repositories import projects as projects_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}/analytics", tags=["analytics"])


def _ensure_project(db: Session, project_id: uuid.UUID) -> None:
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")


@router.get("/benchmark", response_model=BenchmarkReport)
def read_benchmark(
    project_id: uuid.UUID,
    history_days: int | None = Query(default=None, ge=1, le=3650),
    db: Session = Depends(get_db),
) -> BenchmarkReport:
    """Возвращает сравнение цен, ассортимента и истории цен."""
    _ensure_project(db, project_id)
    settings = get_settings()
    offers = catalog_repo.latest_offers(db, project_id)
    history = catalog_repo.offer_history(db, project_id)
    payload = build_benchmark(
        project_id=project_id,
        offers=offers,
        history=history,
        now=datetime.now(UTC),
        ttl_days=settings.price_ttl_days,
        min_competitor_offers=settings.min_competitor_offers,
        history_days=history_days,
    )
    return BenchmarkReport.model_validate(payload)


@router.get("/offers/{listing_id}/history", response_model=ListingHistoryResponse)
def read_listing_history(
    project_id: uuid.UUID,
    listing_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ListingHistoryResponse:
    """История одной карточки: по ней видно, что изменилось с прошлого прогона."""
    _ensure_project(db, project_id)
    settings = get_settings()
    offers = {offer.listing_id: offer for offer in catalog_repo.latest_offers(db, project_id)}
    offer = offers.get(listing_id)
    if offer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "карточка не найдена")
    history = catalog_repo.offer_history(db, project_id, listing_id=listing_id)
    payload = listing_history(
        offer=offer,
        raw_history=history.get(listing_id, []),
        now=datetime.now(UTC),
        ttl_days=settings.price_ttl_days,
    )
    return ListingHistoryResponse.model_validate(
        {"project_id": project_id, "listing_id": listing_id, "history": payload}
    )
