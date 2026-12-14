"""Сохраняет, обновляет и выдаёт отзывы с найденными темами."""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.reviews.frequency import EvidenceReview
from app.reviews.sanitize import mask_review
from app.reviews.schema import ReviewRecord
from app.storage.models import ProductListing, Review, ReviewInsight, Source
from app.storage.models.enums import InsightType, ReviewSentiment


@dataclass(frozen=True)
class ReviewRow:
    """Отзыв для списка в интерфейсе: уже обезличенный текст и его аспекты."""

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
    aspects: tuple[tuple[str, str], ...]
    untrusted_flags: tuple[str, ...]


@dataclass(frozen=True)
class ReviewImportSummary:
    """Итог загрузки корпуса: сколько создано, обновлено и сколько пропущено."""

    created: int = 0
    updated: int = 0
    insights: int = 0
    skipped: list[str] = field(default_factory=list)


def _insight_type(aspect_sentiment: str) -> InsightType:
    """Тональность → тип: проблема, преимущество или простое упоминание."""
    if aspect_sentiment == ReviewSentiment.NEGATIVE.value:
        return InsightType.PROBLEM
    if aspect_sentiment == ReviewSentiment.POSITIVE.value:
        return InsightType.STRENGTH
    return InsightType.MENTION


def save_reviews(
    db: Session,
    *,
    project_id: uuid.UUID,
    source: Source,
    reviews: Iterable[ReviewRecord],
    synthetic: bool,
) -> ReviewImportSummary:
    """Пишет отзывы и их аспекты. Отзыв опознаётся по (источник, внешний id)."""
    created = updated = insights_written = 0
    skipped: list[str] = []
    retention = "synthetic_fixture: бессрочно, корпус демо-проекта" if synthetic else ""

    listing_ids = {
        listing.source_product_id: listing.id
        for listing in db.scalars(
            select(ProductListing).where(ProductListing.source_id == source.id)
        )
    }

    for item in reviews:
        if not item.source_url:
            skipped.append(f"{item.external_review_id}: нет источника")
            continue

        review = db.scalar(
            select(Review).where(
                Review.source_id == source.id,
                Review.external_review_id == item.external_review_id,
            )
        )
        listing_id = item.product_listing_id or listing_ids.get(item.external_review_id)
        if review is None:
            review = Review(
                project_id=project_id,
                source_id=source.id,
                external_review_id=item.external_review_id,
                text_masked=item.text,
                review_date=item.review_date,  # type: ignore[arg-type]
                captured_at=datetime.now(UTC),
                source_url=item.source_url,
                access_mode=source.access_mode,
                retention_policy=retention,
                pii_removed_json=list(item.pii_removed),
                untrusted_flags_json=list(item.untrusted_flags),
            )
            db.add(review)
            created += 1
        else:
            review.text_masked = item.text
            review.review_date = item.review_date  # type: ignore[assignment]
            review.source_url = item.source_url
            review.pii_removed_json = list(item.pii_removed)
            review.untrusted_flags_json = list(item.untrusted_flags)
            updated += 1
        review.product_listing_id = listing_id
        review.rating = item.rating
        db.flush()

        
        db.execute(delete(ReviewInsight).where(ReviewInsight.review_id == review.id))
        for mention in item.aspects:
            db.add(
                ReviewInsight(
                    project_id=project_id,
                    review_id=review.id,
                    aspect=mention.aspect,
                    sentiment=mention.sentiment,
                    insight_type=_insight_type(mention.sentiment.value),
                    confidence=mention.confidence,
                    evidence_quote=mask_review(mention.quote)[0][:500],
                )
            )
            insights_written += 1

    db.commit()
    return ReviewImportSummary(
        created=created, updated=updated, insights=insights_written, skipped=skipped
    )


def list_reviews(
    db: Session,
    project_id: uuid.UUID,
    *,
    source_id: uuid.UUID | None = None,
    aspect: str | None = None,
    sentiment: str | None = None,
    rating_max: int | None = None,
    limit: int = 200,
) -> list[ReviewRow]:
    """Возвращает отзывы проекта, выбранные по заданным условиям."""
    query = (
        select(Review, Source, ProductListing)
        .join(Source, Source.id == Review.source_id)
        .outerjoin(ProductListing, ProductListing.id == Review.product_listing_id)
        .where(Review.project_id == project_id)
        .order_by(Review.review_date.desc(), Review.external_review_id)
    )
    if source_id is not None:
        query = query.where(Review.source_id == source_id)
    if rating_max is not None:
        query = query.where(Review.rating <= rating_max)
    if aspect is not None or sentiment is not None:
        subquery = select(ReviewInsight.review_id).where(ReviewInsight.project_id == project_id)
        if aspect is not None:
            subquery = subquery.where(ReviewInsight.aspect == aspect)
        if sentiment is not None:
            subquery = subquery.where(ReviewInsight.sentiment == sentiment)
        query = query.where(Review.id.in_(subquery))

    rows = db.execute(query.limit(limit)).all()
    if not rows:
        return []
    ids = [review.id for review, _, _ in rows]
    insights: dict[uuid.UUID, list[tuple[str, str]]] = {}
    for review_id, aspect_value, sentiment_value in db.execute(
        select(ReviewInsight.review_id, ReviewInsight.aspect, ReviewInsight.sentiment).where(
            ReviewInsight.review_id.in_(ids)
        )
    ).all():
        insights.setdefault(review_id, []).append((aspect_value.value, sentiment_value.value))

    return [
        ReviewRow(
            review_id=review.id,
            external_review_id=review.external_review_id,
            source_id=review.source_id,
            source_title=source.display_name,
            listing_id=review.product_listing_id,
            listing_title=listing.title_raw if listing is not None else None,
            rating=review.rating,
            review_date=review.review_date,
            captured_at=review.captured_at,
            text=review.text_masked,
            source_url=review.source_url,
            aspects=tuple(sorted(insights.get(review.id, []))),
            untrusted_flags=tuple(review.untrusted_flags_json or ()),
        )
        for review, source, listing in rows
    ]


def review_evidence(
    db: Session, project_id: uuid.UUID, *, source_id: uuid.UUID | None = None
) -> tuple[list[tuple[uuid.UUID, str, str, str, str]], dict[uuid.UUID, EvidenceReview], bool]:
    """Всё для : строки аспектов, справочник отзывов и метка «корпус синтетический»."""
    insights_query = select(
        ReviewInsight.review_id,
        ReviewInsight.aspect,
        ReviewInsight.sentiment,
        ReviewInsight.insight_type,
        ReviewInsight.evidence_quote,
    ).where(ReviewInsight.project_id == project_id)
    reviews_query = (
        select(Review, Source)
        .join(Source, Source.id == Review.source_id)
        .where(Review.project_id == project_id)
    )
    if source_id is not None:
        
        reviews_query = reviews_query.where(Review.source_id == source_id)
        insights_query = insights_query.where(
            ReviewInsight.review_id.in_(
                select(Review.id).where(
                    Review.project_id == project_id, Review.source_id == source_id
                )
            )
        )

    insights = [
        (review_id, aspect.value, sentiment.value, insight_type.value, quote)
        for review_id, aspect, sentiment, insight_type, quote in db.execute(insights_query).all()
    ]
    review_rows = db.execute(reviews_query).all()
    reviews = {
        review.id: EvidenceReview(
            review_id=review.id,
            external_review_id=review.external_review_id,
            source_title=source.display_name,
            source_url=review.source_url,
            review_date=review.review_date,
            rating=review.rating,
            quote="",
        )
        for review, source in review_rows
    }
    synthetic = bool(review_rows) and all(
        "synthetic" in (review.retention_policy or "") for review, _ in review_rows
    )
    return insights, reviews, synthetic


def source_label(db: Session, source_id: uuid.UUID) -> str | None:
    """Имя источника для оговорки «откуда выборка»."""
    return db.scalar(select(Source.display_name).where(Source.id == source_id))


def review_totals(db: Session, project_id: uuid.UUID) -> dict[str, int]:
    """Счётчики для шапки: отзывов, источников, аспектов."""
    reviews = db.scalar(
        select(func.count(Review.id)).where(Review.project_id == project_id)
    )
    insights = db.scalar(
        select(func.count(ReviewInsight.id)).where(ReviewInsight.project_id == project_id)
    )
    sources = db.scalar(
        select(func.count(func.distinct(Review.source_id))).where(
            Review.project_id == project_id
        )
    )
    return {
        "reviews": int(reviews or 0),
        "insights": int(insights or 0),
        "sources": int(sources or 0),
    }
