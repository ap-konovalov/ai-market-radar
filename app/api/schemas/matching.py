"""Описывает пары товаров и решения по их сопоставлению."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.storage.models.enums import MatchRelation, MatchStatus, MatchType


class ListingComparison(BaseModel):
    """Характеристики и последняя цена карточки для сравнения в интерфейсе."""

    brand: str | None
    model: str | None
    sku: str | None
    gtin: str | None
    category: str | None
    config: dict[str, object]
    price: float | None
    currency: str | None
    price_type: str | None
    production_time_days: int | None


class MatchItem(BaseModel):
    """Одна пара карточек в очереди подтверждения."""

    match_id: uuid.UUID
    relation: MatchRelation
    match_type: MatchType
    status: MatchStatus
    score: float
    explanation: str
    product_id: uuid.UUID | None
    listing_a_id: uuid.UUID
    listing_a_title: str
    listing_a_source: str
    listing_a_role: str
    listing_a_comparison: ListingComparison
    listing_b_id: uuid.UUID
    listing_b_title: str
    listing_b_source: str
    listing_b_role: str
    listing_b_comparison: ListingComparison
    reviewed_by: str | None
    reviewed_at: datetime | None


class MatchListResponse(BaseModel):
    """Очередь пар и счётчики по отношению и статусу."""

    project_id: uuid.UUID
    total: int
    by_relation: dict[str, int]
    by_status: dict[str, int]
    items: list[MatchItem]


class MatchDecisionIn(BaseModel):
    """Решение человека по паре: подтвердить или отклонить."""

    status: MatchStatus = Field(description="confirmed или rejected")
    reviewed_by: str | None = Field(default=None, max_length=120)


class CategoryItem(BaseModel):
    """Подкатегория таксономии."""

    category_id: uuid.UUID
    slug: str
    name: str


class MatchingHealth(BaseModel):
    """Сводка для страницы: сколько пар в каком состоянии."""

    exact: int
    comparable: int
    similar: int
    confirmed: int
    suggested: int
    rejected: int
