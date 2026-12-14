"""Сохраняет результаты анализа и обновляет решения пользователя."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.schema import ResearchReport
from app.storage.models import AnalysisRun, RecommendationRecord
from app.storage.models.enums import RecommendationStatus, RunStatus


class RecommendationNotFound(LookupError):
    """Рекомендации нет в этом проекте. Чужой id не подтверждает своего существования."""


def save_run(
    db: Session,
    *,
    project_id: uuid.UUID,
    report: ResearchReport,
) -> tuple[AnalysisRun, list[RecommendationRecord]]:
    """Пишет прогон и рекомендации. Id рекомендации включает прогон — повторов нет."""
    run = AnalysisRun(
        project_id=project_id,
        question=report.question,
        status=RunStatus(report.status),
        plan_json=report.plan.model_dump(mode="json"),
        data_quality_json=(
            report.data_quality.model_dump(mode="json") if report.data_quality else None
        ),
        evidence_json={
            key: value.model_dump(mode="json") for key, value in report.evidence.items()
        },
        rejected_json=[item.model_dump(mode="json") for item in report.rejected],
        signals_json={},
        iterations=report.iterations,
        llm_calls=report.llm_calls,
        tool_calls=report.tool_calls,
        duration_ms=report.duration_ms,
        errors_json=list(report.errors),
        trace_url=report.trace_url,
        finished_at=datetime.now(UTC),
        prompt_versions_json=report.prompt_versions,
        model_settings_json=report.model_settings,
        usage_json=report.usage.model_dump(mode="json"),
        node_metrics_json=[item.model_dump(mode="json") for item in report.node_metrics],
        variant=report.variant,
    )
    db.add(run)
    db.flush()

    records: list[RecommendationRecord] = []
    for item in report.recommendations:
        
        record_id = f"{run.id}:{item.recommendation_id}"[:50]
        record = RecommendationRecord(
            id=record_id,
            project_id=project_id,
            run_id=run.id,
            title=item.title,
            hypothesis=item.hypothesis,
            business_area=item.business_area,
            why_now=item.why_now,
            supporting_signals_json=list(item.supporting_signals),
            evidence_ids_json=list(item.evidence_ids),
            expected_metric=item.expected_metric,
            expected_direction=item.expected_direction,
            effort_estimate=item.effort_estimate,
            risk=item.risk,
            confidence_level=item.confidence_level,
            limitations=item.limitations,
            review_status=item.review_status,
            review_reasons_json=list(item.review_reasons),
            status=item.status,
            generated_by=item.generated_by,
        )
        db.add(record)
        records.append(record)
    db.commit()
    return run, records


def get_run(db: Session, project_id: uuid.UUID, run_id: uuid.UUID) -> AnalysisRun | None:
    return db.scalar(
        select(AnalysisRun).where(
            AnalysisRun.project_id == project_id, AnalysisRun.id == run_id
        )
    )


def list_runs(db: Session, project_id: uuid.UUID, *, limit: int = 20) -> list[AnalysisRun]:
    return list(
        db.scalars(
            select(AnalysisRun)
            .where(AnalysisRun.project_id == project_id)
            .order_by(AnalysisRun.created_at.desc(), AnalysisRun.id)
            .limit(limit)
        )
    )


def list_recommendations(
    db: Session,
    project_id: uuid.UUID,
    *,
    status: RecommendationStatus | None = None,
    run_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[RecommendationRecord]:
    query = select(RecommendationRecord).where(RecommendationRecord.project_id == project_id)
    if status is not None:
        query = query.where(RecommendationRecord.status == status)
    if run_id is not None:
        query = query.where(RecommendationRecord.run_id == run_id)
    return list(
        db.scalars(query.order_by(RecommendationRecord.created_at.desc(), RecommendationRecord.id))
    )[:limit]


def decide(
    db: Session,
    project_id: uuid.UUID,
    recommendation_id: str,
    *,
    approved: bool,
    note: str = "",
) -> RecommendationRecord:
    """Решение человека: approved / rejected. Прочие статусы здесь не ставятся."""
    record = db.scalar(
        select(RecommendationRecord).where(
            RecommendationRecord.project_id == project_id,
            RecommendationRecord.id == recommendation_id,
        )
    )
    if record is None:
        raise RecommendationNotFound(recommendation_id)
    record.status = (
        RecommendationStatus.APPROVED if approved else RecommendationStatus.REJECTED
    )
    record.decision_note = note
    record.decided_at = datetime.now(UTC)
    db.commit()
    return record
