"""Описывает итоговый отчёт и сравнение результатов анализа."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.api.schemas.analytics import BenchmarkReport


class EvidenceOut(BaseModel):
    """Доказательство в отчёте: тип, адрес источника, выдержка и когда снято."""

    evidence_id: str
    evidence_type: str
    source_url: str
    excerpt: str = ""
    captured_at: datetime | None = None
    limitations: str = ""


class ReportRecommendation(BaseModel):
    """Рекомендация прогона с решением человека и ссылками на доказательства."""

    recommendation_id: str
    title: str
    hypothesis: str
    business_area: str
    why_now: str = ""
    expected_metric: str
    expected_direction: str
    confidence_level: str
    limitations: str
    review_status: str
    status: str
    evidence: list[EvidenceOut] = Field(default_factory=list)


class RejectedItem(BaseModel):
    """Хранит рекомендацию, которую не приняли, и причины отказа."""

    title: str
    hypothesis: str
    review_reasons: list[str] = Field(default_factory=list)


class ReportRun(BaseModel):
    """Прогон, на котором построена часть рекомендаций отчёта."""

    run_id: uuid.UUID
    question: str
    status: str
    created_at: datetime | None
    finished_at: datetime | None
    iterations: int
    llm_calls: int
    tool_calls: int
    duration_ms: int
    data_quality: dict | None = None
    recommendations: list[ReportRecommendation]
    rejected: list[RejectedItem]
    errors: list[str] = Field(default_factory=list)
    trace_url: str | None = None


class ReviewSample(BaseModel):
    """Размер и состав выборки отзывов: число и даты видны рядом с каждой долей."""

    reviews_total: int
    sources: dict[str, int]
    date_from: date | None = None
    date_to: date | None = None
    synthetic: bool = True


class ReviewQuote(BaseModel):
    """Цитата из отзыва, на которой держится доля: дата, источник и ссылка."""

    source_title: str
    source_url: str
    review_date: str
    rating: int | None = None
    quote: str
    sentiment: str


class AspectSummary(BaseModel):
    """Аспект в отчёте: доля, число упоминаний и цитаты-основания."""

    aspect: str
    label: str
    share: float
    count: int
    reviews_mentioning: int
    evidence: list[ReviewQuote] = Field(default_factory=list)


class ReportReviews(BaseModel):
    """Потребности покупателей: проблемы и преимущества по аспектам с оговоркой."""

    sample: ReviewSample
    caveat: str
    problems: list[AspectSummary] = Field(default_factory=list)
    strengths: list[AspectSummary] = Field(default_factory=list)


class ProjectReport(BaseModel):
    """Итоговый отчёт: сводка проекта, цены, отзывы и рекомендации прогона."""

    project_id: uuid.UUID
    generated_at: datetime
    history_days: int | None
    benchmark: BenchmarkReport
    reviews: ReportReviews
    run: ReportRun | None = None


class PriceSeriesPoint(BaseModel):
    captured_at: datetime
    price: float


class PriceSeries(BaseModel):
    listing_id: str
    title: str
    points: list[PriceSeriesPoint]


class PriceSeriesResponse(BaseModel):
    project_id: uuid.UUID
    series: list[PriceSeries]


class RunSummary(BaseModel):
    run_id: uuid.UUID
    question: str
    status: str
    created_at: datetime | None
    recommendations: int
    rejected_by_reviewer: int
    approved_by_human: int
    rejected_by_human: int
    iterations: int
    llm_calls: int
    tool_calls: int
    duration_ms: int


class RunComparison(BaseModel):
    project_id: uuid.UUID
    left: RunSummary
    right: RunSummary
    same_recommendations: list[str]
    only_left: list[str]
    only_right: list[str]


