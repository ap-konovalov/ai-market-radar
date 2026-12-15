"""Собирает итоговый отчёт, сравнивает запуски и показывает оценку качества."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from app.analytics.benchmark import build_benchmark
from app.reviews.frequency import compute_issue_frequency
from app.storage.models import AnalysisRun
from app.storage.models.enums import SourceType
from app.storage.repositories import agents as agents_repo
from app.storage.repositories import catalog as catalog_repo
from app.storage.repositories import reviews as reviews_repo


@dataclass
class RecommendationView:
    """Рекомендация прогона с доказательствами: то, что попадает в отчёт."""

    recommendation_id: str
    title: str
    hypothesis: str
    business_area: str
    why_now: str
    expected_metric: str
    expected_direction: str
    confidence_level: str
    limitations: str
    review_status: str
    status: str
    evidence: list[dict] = field(default_factory=list)


def _evidence(item) -> list[dict]:
    """Цитаты-основания одного аспекта: у каждой дата, источник и ссылка на отзыв."""
    return [
        {
            "source_title": row.source_title,
            "source_url": row.source_url,
            "review_date": row.review_date.isoformat(),
            "rating": row.rating,
            "quote": row.quote,
            "sentiment": row.sentiment,
        }
        for row in item.evidence
    ]


def _run_recommendations(db: Session, run: AnalysisRun) -> list[RecommendationView]:
    stored = agents_repo.list_recommendations(db, run.project_id, run_id=run.id, limit=50)
    evidence = run.evidence_json or {}
    views: list[RecommendationView] = []
    for item in stored:
        views.append(
            RecommendationView(
                recommendation_id=item.id,
                title=item.title,
                hypothesis=item.hypothesis,
                business_area=item.business_area.value,
                why_now=item.why_now,
                expected_metric=item.expected_metric,
                expected_direction=item.expected_direction,
                confidence_level=item.confidence_level,
                limitations=item.limitations,
                review_status=item.review_status.value,
                status=item.status.value,
                evidence=[
                    {"evidence_id": key, **evidence[key]}
                    for key in (item.evidence_ids_json or ())
                    if key in evidence
                ],
            )
        )
    return views


def build_report(
    db: Session,
    project_id: uuid.UUID,
    *,
    run_id: uuid.UUID | None,
    history_days: int | None,
    now: datetime,
    ttl_days: int,
    min_competitor_offers: int,
) -> dict:
    """Отчёт по проекту: сводка цен, покрытие, разрыв, отзывы и рекомендации прогона.

    Рекомендации берутся из одного прогона (последнего, если `run_id` не задан): если смешать
    все прогоны, одна и та же мысль попадёт в отчёт дважды.
    """
    offers = catalog_repo.latest_offers(db, project_id)
    history = catalog_repo.offer_history(db, project_id)
    benchmark = build_benchmark(
        project_id=project_id,
        offers=offers,
        history=history,
        now=now,
        ttl_days=ttl_days,
        min_competitor_offers=min_competitor_offers,
        history_days=history_days,
    )

    insights, reviews, synthetic = reviews_repo.review_evidence(db, project_id)
    review_report = compute_issue_frequency(
        insights=insights, reviews=reviews, synthetic=synthetic
    )

    run: AnalysisRun | None = None
    if run_id is not None:
        run = agents_repo.get_run(db, project_id, run_id)
        if run is None:
            raise LookupError(str(run_id))
    else:
        runs = agents_repo.list_runs(db, project_id, limit=1)
        run = runs[0] if runs else None

    return {
        "project_id": project_id,
        "generated_at": now,
        "history_days": history_days,
        "benchmark": benchmark,
        "reviews": {
            "sample": {
                "reviews_total": review_report.sample.reviews_total,
                "sources": review_report.sample.sources,
                "date_from": review_report.sample.date_from,
                "date_to": review_report.sample.date_to,
                "synthetic": review_report.sample.synthetic,
            },
            "caveat": review_report.caveat,
            "problems": [
                {
                    "aspect": item.aspect,
                    "label": item.label,
                    "problem_share": item.problem_share,
                    "problems": item.problems,
                    "reviews_mentioning": item.reviews_mentioning,
                    "evidence": _evidence(item),
                }
                for item in review_report.problems
            ],
            "strengths": [
                {
                    "aspect": item.aspect,
                    "label": item.label,
                    "mention_share": item.mention_share,
                    "strengths": item.strengths,
                    "reviews_mentioning": item.reviews_mentioning,
                }
                for item in review_report.strengths
            ],
        },
        "run": (
            {
                "run_id": run.id,
                "question": run.question,
                "status": run.status.value,
                "created_at": run.created_at,
                "finished_at": run.finished_at,
                "iterations": run.iterations,
                "llm_calls": run.llm_calls,
                "tool_calls": run.tool_calls,
                "duration_ms": run.duration_ms,
                "data_quality": run.data_quality_json,
                "recommendations": [asdict(item) for item in _run_recommendations(db, run)],
                "rejected": [
                    {"title": item.get("title", ""), "hypothesis": item.get("hypothesis", ""),
                     "review_reasons": item.get("review_reasons") or []}
                    for item in (run.rejected_json or [])
                ],
                "errors": list(run.errors_json or ()),
                "trace_url": run.trace_url,
            }
            if run is not None
            else None
        ),
    }


def price_history_series(db: Session, project_id: uuid.UUID, limit: int = 500) -> list[dict]:
    """Ряды цен своих карточек: точки для графика «своя цена за период».

    Берутся только карточки своего магазина: динамика товара конкурента интересна в его
    карточке, а не в сводном графике. Значения — числа ровно из снимков, без пересчёта.
    """
    from app.storage.repositories import sources as sources_repo

    sources = sources_repo.list_sources(db, project_id, SourceType.OWN_STORE)
    own_ids = {source.id for source in sources}
    if not own_ids:
        return []
    rows = catalog_repo.list_catalog(db, project_id, limit=limit)
    own = {entry.listing_id: entry for entry in rows if entry.source_id in own_ids}
    if not own:
        return []
    history = catalog_repo.offer_history(db, project_id)
    series: list[dict] = []
    for listing_id, entry in own.items():
        points = [
            {"captured_at": captured_at.isoformat(), "price": float(price)}
            for captured_at, price, _ in history.get(listing_id, [])
            if price is not None
        ]
        if len(points) >= 2:
            series.append(
                {"listing_id": str(listing_id), "title": entry.title, "points": points}
            )
    return series


def _norm(title: str) -> str:
    """Нормализует регистр и пробелы заголовка для сравнения рекомендаций."""
    return " ".join(title.casefold().split())


def compare_runs(db: Session, project_id: uuid.UUID, left: uuid.UUID, right: uuid.UUID) -> dict:
    """Сравнение двух прогонов: метрики прогона и состав рекомендаций.

    Рекомендации сопоставляются по заголовку и области: id прогона уникален, поэтому id
    для сравнения не годится — вторая итерация той же мысли иначе выглядела бы новой.
    """
    runs = []
    for run_id in (left, right):
        run = agents_repo.get_run(db, project_id, run_id)
        if run is None:
            raise LookupError(str(run_id))
        runs.append(run)
    left_run, right_run = runs

    def summary(run: AnalysisRun) -> dict:
        stored = agents_repo.list_recommendations(db, project_id, run_id=run.id, limit=50)
        approved = sum(1 for item in stored if item.status.value == "approved")
        rejected_by_human = sum(1 for item in stored if item.status.value == "rejected")
        keys = {f"{item.business_area.value}|{_norm(item.title)}" for item in stored}
        return {
            "run_id": run.id,
            "question": run.question,
            "status": run.status.value,
            "created_at": run.created_at,
            "recommendations": len(stored),
            "rejected_by_reviewer": len(run.rejected_json or ()),
            "approved_by_human": approved,
            "rejected_by_human": rejected_by_human,
            "iterations": run.iterations,
            "llm_calls": run.llm_calls,
            "tool_calls": run.tool_calls,
            "duration_ms": run.duration_ms,
            "_keys": keys,
        }

    left_summary = summary(left_run)
    right_summary = summary(right_run)
    left_keys = left_summary.pop("_keys")
    right_keys = right_summary.pop("_keys")
    return {
        "project_id": project_id,
        "left": left_summary,
        "right": right_summary,
        "same_recommendations": sorted(left_keys & right_keys),
        "only_left": sorted(left_keys - right_keys),
        "only_right": sorted(right_keys - left_keys),
    }


