"""Описывает карточку товара и список карточек в ответе."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.storage.models.enums import AvailabilityStatus, ExtractionMethod, PriceType


class CatalogItem(BaseModel):
    """Одна карточка: что нашли, насколько уверенно и по какой цене."""

    listing_id: uuid.UUID
    source_id: uuid.UUID
    source_title: str
    source_role: str
    title: str
    brand: str | None
    product_url: str
    image: str | None
    method: ExtractionMethod
    confidence: float | None
    missing_fields: list[str]
    notes: list[str]
    field_sources: dict[str, str]
    product_id: uuid.UUID | None
    price: str | None
    currency: str
    price_type: PriceType
    original_price: str | None
    availability: AvailabilityStatus
    production_time_days: int | None
    captured_at: datetime | None


class CatalogResponse(BaseModel):
    """Каталог проекта и счётчики: по способу извлечения и по источнику."""

    project_id: uuid.UUID
    total: int
    by_method: dict[str, int]
    by_source: dict[str, int]
    items: list[CatalogItem]
