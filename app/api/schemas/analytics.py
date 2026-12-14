"""Описывает ответы со сравнением цен и их историей."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class OfferRef(BaseModel):
    """Предложение со ссылкой на источник: по source_url открывается страница товара."""

    product_key: str
    listing_id: str
    source_role: str
    source_title: str
    title: str
    price: str | None
    currency: str
    price_type: str
    availability: str
    production_time_days: int | None
    captured_at: datetime
    source_url: str
    fresh: bool


class PriceMetricItem(BaseModel):
    """Один товар с посчитанным индексом и позицией относительно медианы."""

    product_key: str
    title: str
    category_slug: str | None
    relation: str
    relation_note: str
    own_price: str
    competitor_prices: list[str | None]
    median_competitor_price: str
    min_competitor_price: str
    max_competitor_price: str
    index: float
    position: str
    single_source: bool
    own_production_time_days: int | None
    competitor_production_time_days: list[int | None]
    evidence_ids: list[str]
    own_offer: OfferRef
    competitor_offers: list[OfferRef]


class SkippedItem(BaseModel):
    """Товар, который не участвовал в сравнении, и причина."""

    product_key: str
    title: str
    category_slug: str | None
    reason: str
    reason_code: str
    own_offer: OfferRef | None
    competitor_offers: list[OfferRef]
    stale_offers: list[OfferRef]


class CoverageGroupItem(BaseModel):
    """Покрытие внутри подкатегории."""

    slug: str | None
    name: str
    own_total: int
    covered: int
    rate: float


class CoverageItem(BaseModel):
    """Product Coverage: доля своих товаров, у которых есть достаточно конкурентов."""

    own_total: int
    covered: int
    rate: float
    threshold: int
    by_category: list[CoverageGroupItem]


class GapItemSchema(BaseModel):
    """Один разрыв ассортимента: подкатегория или конфигурация."""

    kind: str
    key: str
    label: str
    competitors: list[str]
    competitor_count: int
    min_price: str | None
    max_price: str | None
    examples: list[dict[str, str]]


class AssortmentItem(BaseModel):
    """Ассортиментный разрыв и оговорка о том, что это сигнал, а не возможность."""

    threshold: int
    caveat: str
    categories: list[GapItemSchema]
    products: list[GapItemSchema]


class HistoryPointItem(BaseModel):
    """Одно наблюдение цены."""

    captured_at: datetime
    price: str | None
    price_type: str
    change: str | None
    change_pct: float | None


class HistoryItem(BaseModel):
    """История одной карточки с итогом периода."""

    listing_id: str
    source_title: str
    title: str
    source_url: str
    changed: bool
    net_change: str | None
    price_type_changed: bool
    points: list[HistoryPointItem]


class BenchmarkSettings(BaseModel):
    """Параметры, с которыми посчитан отчёт, и обязательные подписи."""

    price_ttl_days: int
    min_competitor_offers: int
    stale_cutoff: datetime
    comparable_note: str
    assortment_caveat: str


class BenchmarkSummary(BaseModel):
    """Короткая сводка для шапки отчёта."""

    compared: int
    skipped: int
    comparable: int
    exact: int
    single_source: int
    stale_offers: int
    price_changes: int
    coverage_rate: float


class BenchmarkReport(BaseModel):
    """Содержит сравнение цен, ассортимента и изменений цен."""

    project_id: uuid.UUID
    generated_at: datetime
    settings: BenchmarkSettings
    summary: BenchmarkSummary
    price: list[PriceMetricItem]
    skipped: list[SkippedItem]
    coverage: CoverageItem
    assortment: AssortmentItem
    history: list[HistoryItem]


class ListingHistory(BaseModel):
    """История одной карточки и её последнее предложение."""

    listing_id: str
    source_title: str
    title: str
    source_url: str
    changed: bool
    net_change: str | None
    price_type_changed: bool
    points: list[HistoryPointItem]
    latest_offer: OfferRef


class ListingHistoryResponse(BaseModel):
    """Ответ истории карточки: найденное или причина, почему её нет."""

    project_id: uuid.UUID
    listing_id: uuid.UUID
    history: ListingHistory | None = Field(default=None)
    error: str | None = None


class ErrorResponse(BaseModel):
    """Ошибка маршрута: только код и текст, без трассировки."""

    detail: str
    extra: dict[str, Any] | None = None
