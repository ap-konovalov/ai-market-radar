"""Описывает данные, которыми обмениваются этапы анализа."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.storage.models.enums import BusinessArea, RecommendationStatus, ReviewStatus

Direction = Literal["up", "down", "unknown"]
Confidence = Literal["low", "medium", "high"]
GeneratedBy = Literal["rule", "llm"]
EvidenceType = Literal[
    "offer_snapshot",
    "price_change",
    "review",
    "review_quote",
    "assortment_gap",
]


class BudgetExceeded(RuntimeError):
    """Лимит вызовов или времени исчерпан. Узел ловит и уходит на детерминированное правило."""







class ResearchLimits(BaseModel):
    """Ограничители одного прогона: итерации, вызовы, время."""

    max_llm_calls: int = Field(default=15, ge=0, le=50)
    max_tool_calls: int = Field(default=24, ge=1, le=200)
    max_iterations: int = Field(default=2, ge=0, le=5)
    max_seconds: float = Field(default=120.0, ge=1.0, le=600.0)
    max_recommendations: int = Field(default=3, ge=1, le=10)
    max_evidence: int = Field(default=6, ge=1, le=20)


class ResearchRequest(BaseModel):
    """Вопрос пользователя. `None` в need_* означает «пусть решит планировщик»."""

    question: str = Field(default="полный обзор категории", max_length=500)
    need_prices: bool | None = None
    need_reviews: bool | None = None
    category: str | None = Field(default=None, max_length=100)
    limits: ResearchLimits = Field(default_factory=ResearchLimits)


class PlannerDecision(BaseModel):
    """Что делаем в этом прогоне: какие аналитики нужны и почему."""

    need_prices: bool
    need_reviews: bool
    rationale: str
    generated_by: GeneratedBy = "rule"
    review_queries: list[dict[str, str]] = Field(default_factory=list)







class DataCheck(BaseModel):
    """Одна проверка Data Quality Gate: что смотрели, что вышло и при каком пороге."""

    name: str
    ok: bool
    value: float
    threshold: float
    note: str


class DataQualitySummary(BaseModel):
    """Итог детерминированного узла: достаточно ли данных и чего именно не хватает."""

    passed: bool
    checks: list[DataCheck] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    total_offers: int = 0
    fresh_offers: int = 0
    compared: int = 0
    reviews_total: int = 0
    stale_share: float = 0.0
    generated_by: Literal["rule"] = "rule"







class Evidence(BaseModel):
    """Конкретное основание вывода: снимок цены, отзыв или измеренный разрыв."""

    evidence_id: str
    evidence_type: EvidenceType
    source_url: str
    source_record_id: str = ""
    captured_at: datetime | None = None
    excerpt: str = ""
    data_quality_score: float = Field(default=1.0, ge=0.0, le=1.0)
    limitations: str = ""

    @property
    def host(self) -> str:
        """Хост источника: по нему считается «сколько независимых источников»."""
        return self.source_url.split("//", 1)[-1].split("/", 1)[0]


class AnalystSignal(BaseModel):
    """Измеренный сигнал: число, полученное кодом, со ссылкой на доказательства."""

    signal_type: str
    entity_id: str | None = None
    metric_name: str
    metric_value: float | str
    note: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    period_end: datetime | None = None
    
    single_source: bool = False


class ToolCallRecord(BaseModel):
    """След одного вызова инструмента: что вызвали, с чем, чем кончилось."""

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    ok: bool
    error: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    duration_ms: float = 0.0
    
    node: str = ""


class NodeMetric(BaseModel):
    """Замер узла или вызова модели: сколько шёл и чем кончился."""

    name: str
    duration_ms: float = 0.0
    llm_calls: int = 0
    prompt_version: str = ""
    error: str = ""


class ModelUsage(BaseModel):
    """Сводные счётчики прогона: вызовы, токены, стоимость и версии промптов."""

    llm_calls: int = 0
    tool_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float | None = None
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    model_settings: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)


class AnalystResult(BaseModel):
    """Итог одного аналитика: сигналы, вызовы инструментов и след, кто что сделал."""

    analyst: Literal["competitor", "customer"]
    signals: list[AnalystSignal] = Field(default_factory=list)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    summary: str = ""
    generated_by: GeneratedBy = "rule"







class Recommendation(BaseModel):
    """Рекомендация в форме . Уверенность — уровень, а не число из головы модели."""

    recommendation_id: str
    title: str = Field(max_length=120)
    hypothesis: str
    business_area: BusinessArea
    why_now: str = ""
    supporting_signals: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    expected_metric: str
    expected_direction: Direction = "unknown"
    effort_estimate: Literal["low", "medium", "high"] = "medium"
    risk: str = ""
    confidence_level: Confidence = "low"
    limitations: str
    status: RecommendationStatus = RecommendationStatus.DRAFT
    review_status: ReviewStatus = ReviewStatus.PENDING
    review_reasons: list[str] = Field(default_factory=list)
    generated_by: GeneratedBy = "rule"

    @field_validator("title", "hypothesis", "limitations")
    @classmethod
    def _collapse(cls, value: str) -> str:
        """Убирает повторы из причин рекомендации."""
        return " ".join(value.split())


class ReviewItem(BaseModel):
    """Хранит результат проверки рекомендации и пояснения к нему."""

    recommendation_id: str
    approved: bool
    rule_reasons: list[str] = Field(default_factory=list)
    llm_reasons: list[str] = Field(default_factory=list)

    @property
    def reasons(self) -> list[str]:
        """Возвращает причины, по которым рекомендацию не приняли."""
        return [*self.rule_reasons, *self.llm_reasons]


class ResearchReport(BaseModel):
    """То, что получает пользователь: план, качество данных, рекомендации и отказы."""

    project_id: str
    question: str
    status: Literal["completed", "insufficient_data", "failed"]
    plan: PlannerDecision
    data_quality: DataQualitySummary | None = None
    recommendations: list[Recommendation] = Field(default_factory=list)
    rejected: list[Recommendation] = Field(default_factory=list)
    evidence: dict[str, Evidence] = Field(default_factory=dict)
    iterations: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    duration_ms: int = 0
    errors: list[str] = Field(default_factory=list)
    trace_url: str | None = None
    generated_at: datetime
    
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    model_settings: dict[str, Any] = Field(default_factory=dict)
    usage: ModelUsage = Field(default_factory=ModelUsage)
    node_metrics: list[NodeMetric] = Field(default_factory=list)
    variant: str = "full"










class PriceBenchmarkArgs(BaseModel):
    """Сводка по ценам и ассортименту проекта."""

    history_days: int | None = Field(default=None, ge=1, le=3650)


class PriceHistoryArgs(BaseModel):
    """История цен: одна карточка или самые заметные изменения всего проекта."""

    listing_id: str | None = None
    limit: int = Field(default=5, ge=1, le=50)


class ReviewSummaryArgs(BaseModel):
    """Сводка частот по аспектам отзывов: сколько проблем и на чём именно."""

    max_aspects: int = Field(default=3, ge=1, le=8)


class ReviewSearchArgs(BaseModel):
    """Хранит запрос и условия поиска по отзывам и описаниям товаров."""

    query: str = Field(min_length=2, max_length=300)
    aspects: list[str] = Field(default_factory=list)
    limit: int = Field(default=3, ge=1, le=10)


class SourceEvidenceArgs(BaseModel):
    """Развернуть доказательство по id: что за источник, когда снято, что сказано."""

    evidence_id: str = Field(min_length=1, max_length=200)
