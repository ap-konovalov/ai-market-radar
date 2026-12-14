"""Возвращает итоговый отчёт, сравнение запусков и оценку качества."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.schemas.reports import (
    AspectSummary,
    PriceSeriesResponse,
    ProjectReport,
    ReportRecommendation,
    ReportRun,
    RunComparison,
    RunSummary,
)
from app.core.config import get_settings
from app.reports import service
from app.storage.db import get_db
from app.storage.repositories import projects as projects_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["reports"])


def _ensure_project(db: Session, project_id: uuid.UUID) -> None:
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")


def _aspects(items: list[dict], key: str, reviews_total: int) -> list[AspectSummary]:
    """Проблемы и преимущества в одном виде: доля, число и размер выборки рядом."""
    result = []
    for item in items:
        count = item["problems"] if key == "problem_share" else item["strengths"]
        share = (
            item[key]
            if key == "problem_share"
            else round(count * 100 / reviews_total, 1) if reviews_total else 0.0
        )
        result.append(
            AspectSummary(
                aspect=item["aspect"],
                label=item["label"],
                share=share,
                count=count,
                reviews_mentioning=item["reviews_mentioning"],
                evidence=item.get("evidence") or [],
            )
        )
    return result


@router.get("/reports/current", response_model=ProjectReport)
def current_report(
    project_id: uuid.UUID,
    run_id: uuid.UUID | None = Query(default=None, description="прогон для раздела рекомендаций"),
    history_days: int | None = Query(default=None, ge=1, le=3650),
    db: Session = Depends(get_db),
) -> ProjectReport:
    """Собирает итоговый отчёт о ценах, ассортименте, отзывах и рекомендациях."""
    _ensure_project(db, project_id)
    settings = get_settings()
    try:
        payload = service.build_report(
            db,
            project_id,
            run_id=run_id,
            history_days=history_days,
            now=datetime.now(UTC),
            ttl_days=settings.price_ttl_days,
            min_competitor_offers=settings.min_competitor_offers,
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "прогон не найден") from None

    run_payload = payload["run"]
    run = None
    if run_payload is not None:
        run = ReportRun(
            **{
                **run_payload,
                "recommendations": [
                    ReportRecommendation.model_validate(item)
                    for item in run_payload["recommendations"]
                ],
            }
        )
    reviews = payload["reviews"]
    return ProjectReport(
        project_id=project_id,
        generated_at=payload["generated_at"],
        history_days=payload["history_days"],
        benchmark=payload["benchmark"],
        reviews={
            "sample": reviews["sample"],
            "caveat": reviews["caveat"],
            "problems": _aspects(
                reviews["problems"], "problem_share", reviews["sample"]["reviews_total"]
            ),
            "strengths": _aspects(
                reviews["strengths"], "mention_share", reviews["sample"]["reviews_total"]
            ),
        },
        run=run,
    )


@router.get("/reports/prices", response_model=PriceSeriesResponse)
def price_series(
    project_id: uuid.UUID,
    limit: int = Query(default=500, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> PriceSeriesResponse:
    """Ряды цен своих карточек: точки для графика динамики."""
    _ensure_project(db, project_id)
    return PriceSeriesResponse(
        project_id=project_id,
        series=service.price_history_series(db, project_id, limit=limit),
    )


@router.get("/reports/compare", response_model=RunComparison)
def compare_runs(
    project_id: uuid.UUID,
    left: uuid.UUID = Query(description="первый прогон"),
    right: uuid.UUID = Query(description="второй прогон"),
    db: Session = Depends(get_db),
) -> RunComparison:
    """Сравнение двух прогонов исследования: метрики и состав рекомендаций."""
    _ensure_project(db, project_id)
    try:
        payload = service.compare_runs(db, project_id, left, right)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "прогон не найден") from None
    return RunComparison(
        project_id=project_id,
        left=RunSummary(**payload["left"]),
        right=RunSummary(**payload["right"]),
        same_recommendations=payload["same_recommendations"],
        only_left=payload["only_left"],
        only_right=payload["only_right"],
    )


