"""Возвращает сводку отзывов, список отзывов и запускает их сбор."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.schemas.reviews import (
    ReviewDetailResponse,
    ReviewIngestResponse,
    ReviewItem,
    ReviewListResponse,
    ReviewSummaryResponse,
)
from app.reviews.frequency import compute_issue_frequency
from app.reviews.ingest import ingest_reviews
from app.storage.db import get_db
from app.storage.models.enums import ReviewAspect, ReviewSentiment
from app.storage.repositories import projects as projects_repo
from app.storage.repositories import reviews as reviews_repo
from app.storage.repositories import sources as sources_repo

router = APIRouter(prefix="/api/v1/projects/{project_id}/reviews", tags=["reviews"])


def _ensure_project(db: Session, project_id: uuid.UUID) -> None:
    if projects_repo.get_project(db, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "проект не найден")


def _sample_payload(sample) -> dict:
    """Размер и состав выборки в одном виде для сводки и для списка."""
    return {
        "reviews_total": sample.reviews_total,
        "sources": sample.sources,
        "date_from": sample.date_from,
        "date_to": sample.date_to,
        "synthetic": sample.synthetic,
        "filters": sample.filters,
    }


def _frequency_item(item) -> dict:
    return {
        "aspect": item.aspect,
        "label": item.label,
        "reviews_mentioning": item.reviews_mentioning,
        "problems": item.problems,
        "strengths": item.strengths,
        "problem_share": item.problem_share,
        "mention_share": item.mention_share,
        "evidence_total": item.evidence_total,
        "evidence": [
            {
                "review_id": evidence.review_id,
                "external_review_id": evidence.external_review_id,
                "source_title": evidence.source_title,
                "source_url": evidence.source_url,
                "review_date": evidence.review_date,
                "rating": evidence.rating,
                "quote": evidence.quote,
                "sentiment": evidence.sentiment,
            }
            for evidence in item.evidence
        ],
    }


def _review_item(row: reviews_repo.ReviewRow) -> ReviewItem:
    return ReviewItem(
        review_id=row.review_id,
        external_review_id=row.external_review_id,
        source_id=row.source_id,
        source_title=row.source_title,
        listing_id=row.listing_id,
        listing_title=row.listing_title,
        rating=row.rating,
        review_date=row.review_date,
        captured_at=row.captured_at,
        text=row.text,
        source_url=row.source_url,
        aspects=[list(item) for item in row.aspects],
        untrusted_flags=list(row.untrusted_flags),
    )


@router.get("/summary", response_model=ReviewSummaryResponse)
def read_review_summary(
    project_id: uuid.UUID,
    source_id: uuid.UUID | None = Query(default=None, description="только один источник"),
    db: Session = Depends(get_db),
) -> ReviewSummaryResponse:
    """Review Issue Frequency: частота проблем и преимуществ по аспектам выборки."""
    _ensure_project(db, project_id)
    if source_id is not None and sources_repo.get_source(db, project_id, source_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "источник не найден")

    insights, reviews, synthetic = reviews_repo.review_evidence(
        db, project_id, source_id=source_id
    )
    filters = {"source_id": str(source_id)} if source_id is not None else {}
    report = compute_issue_frequency(
        insights=insights, reviews=reviews, synthetic=synthetic, filters=filters
    )
    return ReviewSummaryResponse(
        project_id=project_id,
        generated_at=datetime.now(UTC),
        sample=_sample_payload(report.sample),
        caveat=report.caveat,
        problems=[_frequency_item(item) for item in report.problems],
        strengths=[_frequency_item(item) for item in report.strengths],
        aspects=[_frequency_item(item) for item in report.aspects],
    )


@router.get("", response_model=ReviewListResponse)
def read_reviews(
    project_id: uuid.UUID,
    source_id: uuid.UUID | None = Query(default=None),
    aspect: ReviewAspect | None = Query(default=None, description="только с этим аспектом"),
    sentiment: ReviewSentiment | None = Query(default=None),
    rating_max: int | None = Query(default=None, ge=1, le=5),
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> ReviewListResponse:
    """Отзывы проекта с фильтрами: по источнику, аспекту, тональности и низкой оценке."""
    _ensure_project(db, project_id)
    if source_id is not None and sources_repo.get_source(db, project_id, source_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "источник не найден")

    rows = reviews_repo.list_reviews(
        db,
        project_id,
        source_id=source_id,
        aspect=aspect.value if aspect is not None else None,
        sentiment=sentiment.value if sentiment is not None else None,
        rating_max=rating_max,
        limit=limit,
    )
    insights, reviews, synthetic = reviews_repo.review_evidence(
        db, project_id, source_id=source_id
    )
    filters = {
        key: str(value)
        for key, value in (
            ("source_id", source_id),
            ("aspect", aspect.value if aspect else None),
            ("sentiment", sentiment.value if sentiment else None),
            ("rating_max", rating_max),
        )
        if value is not None
    }
    report = compute_issue_frequency(
        insights=insights, reviews=reviews, synthetic=synthetic, filters=filters
    )
    return ReviewListResponse(
        project_id=project_id,
        total=len(rows),
        sample=_sample_payload(report.sample),
        caveat=report.caveat,
        items=[_review_item(row) for row in rows],
    )


@router.post("/sources/{source_id}/ingest", response_model=ReviewIngestResponse)
def ingest_source_reviews(
    project_id: uuid.UUID,
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ReviewIngestResponse:
    """Собирает отзывы одного источника: страницы каталога уже обойдены, адреса берём из sitemap."""
    _ensure_project(db, project_id)
    source = sources_repo.get_source(db, project_id, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "источник не найден")
    summary = ingest_reviews(db, project_id=project_id, source=source)
    return ReviewIngestResponse(
        source_id=source.id,
        pages_fetched=summary.pages_fetched,
        pages_with_reviews=summary.pages_with_reviews,
        reviews_seen=summary.reviews_seen,
        reviews_created=summary.reviews_created,
        reviews_updated=summary.reviews_updated,
        insights=summary.insights,
        untrusted_reviews=summary.untrusted_reviews,
        by_method=summary.by_method,
        skipped=summary.skipped,
        errors=summary.errors,
        classifier=summary.classifier,
    )


@router.get("/{review_id}", response_model=ReviewDetailResponse)
def read_review(
    project_id: uuid.UUID, review_id: uuid.UUID, db: Session = Depends(get_db)
) -> ReviewDetailResponse:
    """Один отзыв по id: по нему из сводки открывается исходный текст."""
    _ensure_project(db, project_id)
    rows = [
        row
        for row in reviews_repo.list_reviews(db, project_id, limit=1000)
        if row.review_id == review_id
    ]
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "отзыв не найден")
    return ReviewDetailResponse(project_id=project_id, review=_review_item(rows[0]))
