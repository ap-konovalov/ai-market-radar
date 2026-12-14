"""Описывает данные для запуска анализа и работы с его рекомендациями."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.storage.models.enums import RecommendationStatus, ReviewStatus, RunStatus


class ResearchLimitsInput(BaseModel):
    """Ограничители прогона, если пользователь хочет их поменять."""

    max_llm_calls: int = Field(default=15, ge=0, le=50)
    max_tool_calls: int = Field(default=24, ge=1, le=200)
    max_iterations: int = Field(default=2, ge=0, le=5)
    max_seconds: float = Field(default=120.0, ge=1.0, le=600.0)
    max_recommendations: int = Field(default=3, ge=1, le=10)
    max_evidence: int = Field(default=6, ge=1, le=20)


class ResearchRunRequest(BaseModel):
    """Вопрос к агенту. Пустые need_* означают «реши сам»."""

    question: str = Field(default="полный обзор категории", max_length=500)
    need_prices: bool | None = None
    need_reviews: bool | None = None
    limits: ResearchLimitsInput | None = None


class EvidenceItem(BaseModel):
    evidence_id: str
    evidence_type: str
    source_url: str
    excerpt: str = ""
    captured_at: str | None = None


class RecommendationItem(BaseModel):
    recommendation_id: str
    title: str
    hypothesis: str
    business_area: str
    why_now: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    expected_metric: str
    expected_direction: str
    confidence_level: str
    limitations: str
    review_status: str
    status: str = "draft"
    review_reasons: list[str] = Field(default_factory=list)


class DataQualityPayload(BaseModel):
    passed: bool
    checks: list[dict] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    compared: int = 0
    reviews_total: int = 0
    stale_share: float = 0.0


class ResearchRunReport(BaseModel):
    """Ответ прогона: план, качество данных, рекомендации и отказы с причиной."""

    project_id: uuid.UUID
    run_id: uuid.UUID
    question: str
    status: str
    plan: dict
    data_quality: DataQualityPayload | None
    recommendations: list[RecommendationItem]
    rejected: list[RecommendationItem]
    evidence: dict[str, EvidenceItem]
    iterations: int
    llm_calls: int
    tool_calls: int
    duration_ms: int
    errors: list[str]
    trace_url: str | None = None
    generated_at: datetime
    
    variant: str = "full"
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    model_settings: dict = Field(default_factory=dict)
    usage: dict = Field(default_factory=dict)
    node_metrics: list[dict] = Field(default_factory=list)


class RecommendationRead(BaseModel):
    """Одна рекомендация из хранилища с решением человека."""

    recommendation_id: str
    run_id: uuid.UUID
    title: str
    hypothesis: str
    business_area: str
    why_now: str
    evidence_ids: list[str]
    expected_metric: str
    expected_direction: str
    effort_estimate: str
    risk: str
    confidence_level: str
    limitations: str
    review_status: ReviewStatus
    review_reasons: list[str]
    status: RecommendationStatus
    decision_note: str
    generated_by: str
    created_at: datetime | None
    decided_at: datetime | None


class RecommendationList(BaseModel):
    project_id: uuid.UUID
    total: int
    items: list[RecommendationRead]


class RecommendationDecisionRequest(BaseModel):
    """Решение человека по рекомендации: принять или отклонить, с короткой пометкой."""

    approved: bool
    note: str = Field(default="", max_length=500)


class RunListItem(BaseModel):
    run_id: uuid.UUID
    question: str
    status: RunStatus
    created_at: datetime | None
    finished_at: datetime | None
    iterations: int
    llm_calls: int
    tool_calls: int
    recommendations: int
