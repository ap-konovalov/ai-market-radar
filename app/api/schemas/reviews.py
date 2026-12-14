"""Описывает сводку и список отзывов, которые возвращает приложение."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field


class SampleInfo(BaseModel):
    """Размер и состав выборки. Всегда идёт рядом с частотой, без исключений."""

    reviews_total: int
    sources: dict[str, int]
    date_from: date | None
    date_to: date | None
    synthetic: bool
    filters: dict[str, str] = Field(default_factory=dict)


class EvidenceReviewItem(BaseModel):
    """Отзыв-основание: source_url открывает страницу с якорем на конкретный отзыв."""

    review_id: uuid.UUID
    external_review_id: str
    source_title: str
    source_url: str
    review_date: date
    rating: int | None
    quote: str
    sentiment: str


class AspectFrequencyItem(BaseModel):
    """Один аспект: сколько отзывов упоминают, сколько из них проблема или преимущество."""

    aspect: str
    label: str
    reviews_mentioning: int
    problems: int
    strengths: int
    problem_share: float
    mention_share: float
    evidence_total: int
    evidence: list[EvidenceReviewItem]


class ReviewSummaryResponse(BaseModel):
    """Сводка по аспектам и обязательная оговорка о природе выборки."""

    project_id: uuid.UUID
    generated_at: datetime
    sample: SampleInfo
    caveat: str
    problems: list[AspectFrequencyItem]
    strengths: list[AspectFrequencyItem]
    aspects: list[AspectFrequencyItem]


class ReviewItem(BaseModel):
    """Хранит результат проверки рекомендации и пояснения к нему."""

    review_id: uuid.UUID
    external_review_id: str
    source_id: uuid.UUID
    source_title: str
    listing_id: uuid.UUID | None
    listing_title: str | None
    rating: int | None
    review_date: date
    captured_at: datetime
    text: str
    source_url: str
    aspects: list[list[str]]
    untrusted_flags: list[str]


class ReviewListResponse(BaseModel):
    """Список отзывов с фильтрами и счётчиками выборки."""

    project_id: uuid.UUID
    total: int
    sample: SampleInfo
    caveat: str
    items: list[ReviewItem]


class ReviewDetailResponse(BaseModel):
    """Содержит отзыв и ссылку на страницу, где его можно прочитать."""

    project_id: uuid.UUID
    review: ReviewItem | None = None
    error: str | None = None


class ReviewIngestResponse(BaseModel):
    """Итог сбора отзывов по одному источнику."""

    source_id: uuid.UUID
    pages_fetched: int
    pages_with_reviews: int
    reviews_seen: int
    reviews_created: int
    reviews_updated: int
    insights: int
    untrusted_reviews: int
    by_method: dict[str, int]
    skipped: list[str]
    errors: list[str]
    classifier: str
