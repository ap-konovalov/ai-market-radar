"""Запускает анализ, показывает его результаты и принимает решения пользователя."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.agents.graph import run_research
from app.agents.schema import ResearchLimits
from app.rag.dependencies import get_search_context
from app.api.schemas.agents import (
    DataQualityPayload,
    EvidenceItem,
    RecommendationDecisionRequest,
    RecommendationItem,
    RecommendationList,
    RecommendationRead,
    ResearchRunReport,
    ResearchRunRequest,
    RunListItem,
)
from app.core.config import get_settings
from app.core.llm import get_llm
from app.core.tracing import create_tracer
from app.storage.db import get_db
from app.storage.models import AnalysisRun, RecommendationRecord
from app.storage.models.enums import RecommendationStatus
from app.storage.repositories import agents as agents_repo
from app.storage.repositories import projects as projects_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["agents"])


def _ensure_project(db: Session, project_id: uuid.UUID) -> None:
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")


def _recommendation(item, stored_ids: list[str], index: int) -> RecommendationItem:
    """Кандидат графа → элемент ответа. Id — сохранённой строки, если она есть."""
    return RecommendationItem(
        recommendation_id=(
            stored_ids[index] if stored_ids and index < len(stored_ids)
            else item.recommendation_id
        ),
        title=item.title,
        hypothesis=item.hypothesis,
        business_area=item.business_area.value,
        why_now=item.why_now,
        evidence_ids=list(item.evidence_ids),
        expected_metric=item.expected_metric,
        expected_direction=item.expected_direction,
        confidence_level=item.confidence_level,
        limitations=item.limitations,
        review_status=item.review_status.value,
        status=item.status.value,
        review_reasons=list(item.review_reasons),
    )


def _record(item: RecommendationRecord) -> RecommendationRead:
    return RecommendationRead(
        recommendation_id=item.id,
        run_id=item.run_id,
        title=item.title,
        hypothesis=item.hypothesis,
        business_area=item.business_area.value,
        why_now=item.why_now,
        evidence_ids=list(item.evidence_ids_json or ()),
        expected_metric=item.expected_metric,
        expected_direction=item.expected_direction,
        effort_estimate=item.effort_estimate,
        risk=item.risk,
        confidence_level=item.confidence_level,
        limitations=item.limitations,
        review_status=item.review_status,
        review_reasons=list(item.review_reasons_json or ()),
        status=item.status,
        decision_note=item.decision_note,
        generated_by=item.generated_by,
        created_at=item.created_at,
        decided_at=item.decided_at,
    )


@router.post("/research/run", response_model=ResearchRunReport)
def run(
    project_id: uuid.UUID,
    request: ResearchRunRequest,
    db: Session = Depends(get_db),
    context=Depends(get_search_context),
) -> ResearchRunReport:
    """Запускает анализ по вопросу пользователя и возвращает результат."""
    _ensure_project(db, project_id)
    settings = get_settings()
    limits = (
        ResearchLimits(**request.limits.model_dump())
        if request.limits is not None
        else ResearchLimits()
    )
    tracer = create_tracer(settings)
    report = run_research(
        db,
        project_id,
        question=request.question,
        need_prices=request.need_prices,
        need_reviews=request.need_reviews,
        limits=limits,
        retriever=getattr(context, "retriever", None),
        tracer=tracer,
        llm=get_llm(settings, tracer),
        now=datetime.now(UTC),
        ttl_days=settings.price_ttl_days,
        min_competitor_offers=settings.min_competitor_offers,
    )
    stored, records = agents_repo.save_run(db, project_id=project_id, report=report)
    evidence = {
        key: EvidenceItem(**value.model_dump(mode="json"))
        for key, value in report.evidence.items()
    }
    
    stored_ids = [record.id for record in records]
    recommendations = [
        _recommendation(item, stored_ids, index)
        for index, item in enumerate(report.recommendations)
    ]
    rejected = [_recommendation(item, [], index) for index, item in enumerate(report.rejected)]
    return ResearchRunReport(
        project_id=project_id,
        run_id=stored.id,
        question=report.question,
        status=report.status,
        plan=report.plan.model_dump(mode="json"),
        data_quality=(
            DataQualityPayload.model_validate(report.data_quality.model_dump(mode="json"))
            if report.data_quality
            else None
        ),
        recommendations=recommendations,
        rejected=rejected,
        evidence=evidence,
        iterations=report.iterations,
        llm_calls=report.llm_calls,
        tool_calls=report.tool_calls,
        duration_ms=report.duration_ms,
        errors=report.errors,
        trace_url=report.trace_url,
        generated_at=report.generated_at,
        variant=report.variant,
        prompt_versions=report.prompt_versions,
        model_settings=report.model_settings,
        usage=report.usage.model_dump(mode="json"),
        node_metrics=[item.model_dump(mode="json") for item in report.node_metrics],
    )



@router.get("/research/runs", response_model=list[RunListItem])
def runs(
    project_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[RunListItem]:
    """История прогонов проекта: что спрашивали и чем закончилось."""
    _ensure_project(db, project_id)
    counts: dict[uuid.UUID, int] = {}
    for record in agents_repo.list_recommendations(db, project_id, limit=1000):
        counts[record.run_id] = counts.get(record.run_id, 0) + 1
    return [
        RunListItem(
            run_id=item.id,
            question=item.question,
            status=item.status,
            created_at=item.created_at,
            finished_at=item.finished_at,
            iterations=item.iterations,
            llm_calls=item.llm_calls,
            tool_calls=item.tool_calls,
            recommendations=counts.get(item.id, 0),
        )
        for item in agents_repo.list_runs(db, project_id, limit=limit)
    ]


@router.get("/recommendations", response_model=RecommendationList)
def recommendations(
    project_id: uuid.UUID,
    status_value: RecommendationStatus | None = Query(
        default=None, alias="status", description="только с этим статусом"
    ),
    run_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> RecommendationList:
    """Список рекомендаций проекта с фильтрами и решением человека."""
    _ensure_project(db, project_id)
    items = agents_repo.list_recommendations(
        db, project_id, status=status_value, run_id=run_id, limit=limit
    )
    return RecommendationList(
        project_id=project_id, total=len(items), items=[_record(item) for item in items]
    )


@router.post(
    "/recommendations/{recommendation_id}/decision", response_model=RecommendationRead
)
def decide(
    project_id: uuid.UUID,
    recommendation_id: str,
    request: RecommendationDecisionRequest,
    db: Session = Depends(get_db),
) -> RecommendationRead:
    """Human Approval: пользователь принимает или отклоняет рекомендацию."""
    _ensure_project(db, project_id)
    try:
        record = agents_repo.decide(
            db,
            project_id,
            recommendation_id,
            approved=request.approved,
            note=request.note,
        )
    except agents_repo.RecommendationNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "рекомендация не найдена") from None
    return _record(record)


@router.get("/research-runs/{run_id}", response_model=ResearchRunReport)
def read_run(
    project_id: uuid.UUID, run_id: uuid.UUID, db: Session = Depends(get_db)
) -> ResearchRunReport:
    """Полный сохранённый результат прогона для восстановления интерфейса."""
    _ensure_project(db, project_id)
    item: AnalysisRun | None = agents_repo.get_run(db, project_id, run_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "прогон не найден")

    records = agents_repo.list_recommendations(db, project_id, run_id=run_id)
    recommendations = [
        RecommendationItem(
            recommendation_id=record.id,
            title=record.title,
            hypothesis=record.hypothesis,
            business_area=record.business_area.value,
            why_now=record.why_now,
            evidence_ids=list(record.evidence_ids_json or ()),
            expected_metric=record.expected_metric,
            expected_direction=record.expected_direction,
            confidence_level=record.confidence_level,
            limitations=record.limitations,
            review_status=record.review_status.value,
            status=record.status.value,
            review_reasons=list(record.review_reasons_json or ()),
        )
        for record in records
    ]
    evidence = {
        key: EvidenceItem(**value)
        for key, value in (item.evidence_json or {}).items()
    }
    rejected = [
        RecommendationItem.model_validate(value)
        for value in (item.rejected_json or [])
    ]
    return ResearchRunReport(
        project_id=project_id,
        run_id=item.id,
        question=item.question,
        status=item.status.value,
        plan=item.plan_json or {},
        data_quality=(
            DataQualityPayload.model_validate(item.data_quality_json)
            if item.data_quality_json
            else None
        ),
        recommendations=recommendations,
        rejected=rejected,
        evidence=evidence,
        iterations=item.iterations,
        llm_calls=item.llm_calls,
        tool_calls=item.tool_calls,
        duration_ms=item.duration_ms,
        errors=list(item.errors_json or ()),
        trace_url=item.trace_url,
        generated_at=item.finished_at or item.created_at or datetime.now(UTC),
        variant=item.variant,
        prompt_versions=item.prompt_versions_json or {},
        model_settings=item.model_settings_json or {},
        usage=item.usage_json or {},
        node_metrics=item.node_metrics_json or [],
    )
