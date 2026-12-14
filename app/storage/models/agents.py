"""Описывает таблицы с результатами анализа и рекомендациями."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.storage.base import Base, JsonType, enum_type
from app.storage.models.enums import (
    BusinessArea,
    RecommendationStatus,
    ReviewStatus,
    RunStatus,
)


class AnalysisRun(Base):
    """Один прогон графа: вопрос, план, качество данных, счётчики и итог."""

    __tablename__ = "analysis_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    question: Mapped[str] = mapped_column(String(500), default="полный обзор категории")
    status: Mapped[RunStatus] = mapped_column(enum_type(RunStatus), default=RunStatus.RUNNING)
    plan_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    data_quality_json: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    
    signals_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    
    evidence_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    
    rejected_json: Mapped[list] = mapped_column(JsonType, default=list)
    iterations: Mapped[int] = mapped_column(default=0)
    llm_calls: Mapped[int] = mapped_column(default=0)
    tool_calls: Mapped[int] = mapped_column(default=0)
    duration_ms: Mapped[int] = mapped_column(default=0)
    errors_json: Mapped[list] = mapped_column(JsonType, default=list)
    trace_url: Mapped[str | None] = mapped_column(String(1000))
    
    prompt_versions_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    model_settings_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    usage_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    node_metrics_json: Mapped[list] = mapped_column(JsonType, default=list)
    variant: Mapped[str] = mapped_column(String(30), default="full")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    recommendations: Mapped[list["RecommendationRecord"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class RecommendationRecord(Base):
    """Рекомендация с историей проверки и решением человека."""

    __tablename__ = "recommendations"
    __table_args__ = (Index("ix_recommendations_project_status", "project_id", "status"),)

    
    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(120))
    hypothesis: Mapped[str] = mapped_column(Text)
    business_area: Mapped[BusinessArea] = mapped_column(enum_type(BusinessArea))
    why_now: Mapped[str] = mapped_column(Text, default="")
    supporting_signals_json: Mapped[list] = mapped_column(JsonType, default=list)
    evidence_ids_json: Mapped[list] = mapped_column(JsonType, default=list)
    expected_metric: Mapped[str] = mapped_column(String(200), default="")
    expected_direction: Mapped[str] = mapped_column(String(20), default="unknown")
    effort_estimate: Mapped[str] = mapped_column(String(20), default="medium")
    risk: Mapped[str] = mapped_column(Text, default="")
    confidence_level: Mapped[str] = mapped_column(String(20), default="low")
    limitations: Mapped[str] = mapped_column(Text, default="")
    
    review_status: Mapped[ReviewStatus] = mapped_column(
        enum_type(ReviewStatus), default=ReviewStatus.PENDING
    )
    review_reasons_json: Mapped[list] = mapped_column(JsonType, default=list)
    status: Mapped[RecommendationStatus] = mapped_column(
        enum_type(RecommendationStatus), default=RecommendationStatus.DRAFT
    )
    generated_by: Mapped[str] = mapped_column(String(20), default="rule")
    decision_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    run: Mapped[AnalysisRun] = relationship(back_populates="recommendations")
