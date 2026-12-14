"""Возвращает список товаров проекта и последние найденные цены."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.schemas.catalog import CatalogItem, CatalogResponse
from app.storage.db import get_db
from app.storage.models.enums import ExtractionMethod
from app.storage.repositories import catalog as catalog_repo
from app.storage.repositories import projects as projects_repo
from app.storage.repositories import sources as sources_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}/catalog", tags=["catalog"])


def _to_item(entry: catalog_repo.CatalogEntry) -> CatalogItem:
    """Датакласс репозитория → схема ответа; деньги строкой, чтобы Decimal не потерял точность."""
    return CatalogItem(
        listing_id=entry.listing_id,
        source_id=entry.source_id,
        source_title=entry.source_title,
        source_role=entry.source_role,
        title=entry.title,
        brand=entry.brand,
        product_url=entry.product_url,
        image=entry.image,
        method=entry.method,
        confidence=float(entry.confidence) if entry.confidence is not None else None,
        missing_fields=list(entry.missing_fields),
        notes=list(entry.notes),
        field_sources=entry.field_sources,
        product_id=entry.product_id,
        price=str(entry.price) if entry.price is not None else None,
        currency=entry.currency,
        price_type=entry.price_type,
        original_price=str(entry.original_price) if entry.original_price is not None else None,
        availability=entry.availability,
        production_time_days=entry.production_time_days,
        captured_at=entry.captured_at,
    )


@router.get("", response_model=CatalogResponse)
def read_catalog(
    project_id: uuid.UUID,
    source_id: uuid.UUID | None = Query(default=None, description="только один источник"),
    method: ExtractionMethod | None = Query(default=None, description="только один способ"),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> CatalogResponse:
    """Карточки каталога проекта с последним известным предложением по каждой."""
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")
    if source_id is not None and sources_repo.get_source(db, project_id, source_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "источник не найден")

    entries = catalog_repo.list_catalog(
        db, project_id, source_id=source_id, method=method, limit=limit
    )
    items = [_to_item(entry) for entry in entries]
    by_method: dict[str, int] = {}
    by_source: dict[str, int] = {}
    for item in items:
        by_method[item.method.value] = by_method.get(item.method.value, 0) + 1
        by_source[item.source_title] = by_source.get(item.source_title, 0) + 1
    return CatalogResponse(
        project_id=project_id,
        total=len(items),
        by_method=by_method,
        by_source=by_source,
        items=items,
    )
