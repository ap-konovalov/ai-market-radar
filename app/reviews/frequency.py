"""Считает, как часто покупатели упоминают каждую тему в отзывах."""

import uuid
from dataclasses import dataclass, field
from datetime import date

from app.reviews.schema import ASPECT_LABELS
from app.storage.models.enums import InsightType, ReviewAspect, ReviewSentiment

EVIDENCE_LIMIT = 20

CAVEAT = (
    "Это частота среди собранных отзывов, а не доля всех покупателей: выборка ограничена "
    "источниками и периодом, которые указаны рядом."
)


@dataclass(frozen=True)
class EvidenceReview:
    """Ссылка на отзыв-основание: по ней интерфейс открывает исходный текст."""

    review_id: uuid.UUID
    external_review_id: str
    source_title: str
    source_url: str
    review_date: date
    rating: int | None
    quote: str
    sentiment: str = "neutral"


@dataclass(frozen=True)
class AspectFrequency:
    """Один аспект в выборке: сколько отзывов его упоминают и сколько из них — проблема."""

    aspect: str
    label: str
    reviews_mentioning: int
    problems: int
    strengths: int
    problem_share: float
    mention_share: float
    evidence_total: int
    evidence: tuple[EvidenceReview, ...] = ()

    @property
    def is_problem(self) -> bool:
        """Проблема — когда негативных упоминаний больше, чем позитивных."""
        return self.problems > self.strengths

    @property
    def is_strength(self) -> bool:
        """Преимущество — когда позитивных упоминаний больше, чем негативных."""
        return self.strengths > self.problems


@dataclass(frozen=True)
class ReviewSample:
    """Размер и состав выборки. Показывается рядом с каждой частотой, без исключений."""

    reviews_total: int
    sources: dict[str, int]
    date_from: date | None
    date_to: date | None
    synthetic: bool
    filters: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class IssueFrequencyReport:
    """Сводка по аспектам выборки плюс обязательная оговорка."""

    sample: ReviewSample
    caveat: str
    problems: tuple[AspectFrequency, ...]
    strengths: tuple[AspectFrequency, ...]
    aspects: tuple[AspectFrequency, ...]


def _evidence_quote(quote: str) -> str:
    """Цитата в ответе: без переносов, чтобы таблица интерфейса осталась читаемой."""
    return " ".join(quote.split())[:300]


def compute_issue_frequency(
    *,
    insights: list[tuple[uuid.UUID, str, str, str, str]],
    reviews: dict[uuid.UUID, EvidenceReview],
    synthetic: bool,
    filters: dict[str, str] | None = None,
) -> IssueFrequencyReport:
    """Считает частоту по аспектам. insights — (review_id, aspect, sentiment, type, quote).

    Знаменатель — число отзывов в выборке, а не число упоминаний: один отзыв может
    говорить о двух аспектах и учитывается в каждом из них, но только один раз в каждом.
    """
    total_reviews = len(reviews)
    per_aspect: dict[ReviewAspect, dict[str, object]] = {}
    for review_id, aspect_raw, sentiment, insight_type, quote in insights:
        aspect = ReviewAspect(aspect_raw)
        bucket = per_aspect.setdefault(
            aspect,
            {"mentioning": set(), "problems": set(), "strengths": set(), "evidence": []},
        )
        bucket["mentioning"].add(review_id)
        if insight_type == InsightType.PROBLEM.value:
            bucket["problems"].add(review_id)
        elif insight_type == InsightType.STRENGTH.value:
            bucket["strengths"].add(review_id)
        
        
        bucket["evidence"].append((review_id, sentiment, quote))  # type: ignore[union-attr]

    frequencies: list[AspectFrequency] = []
    for aspect, bucket in per_aspect.items():
        mentioning = len(bucket["mentioning"])
        problems = len(bucket["problems"])
        strengths = len(bucket["strengths"])
        ordered = sorted(
            bucket["evidence"],  # type: ignore[arg-type]
            key=lambda item: (
                0 if item[1] == ReviewSentiment.NEGATIVE.value else 1,
                -reviews[item[0]].review_date.toordinal() if item[0] in reviews else 0,
            ),
        )
        evidence: list[EvidenceReview] = []
        for review_id, sentiment, quote in ordered[:EVIDENCE_LIMIT]:
            review = reviews.get(review_id)
            if review is None:
                continue
            evidence.append(
                EvidenceReview(
                    review_id=review.review_id,
                    external_review_id=review.external_review_id,
                    source_title=review.source_title,
                    source_url=review.source_url,
                    review_date=review.review_date,
                    rating=review.rating,
                    quote=_evidence_quote(quote),
                    sentiment=sentiment,
                )
            )
        frequencies.append(
            AspectFrequency(
                aspect=aspect.value,
                label=ASPECT_LABELS[aspect],
                reviews_mentioning=mentioning,
                problems=problems,
                strengths=strengths,
                problem_share=round(problems * 100 / total_reviews, 1) if total_reviews else 0.0,
                mention_share=(
                    round(mentioning * 100 / total_reviews, 1) if total_reviews else 0.0
                ),
                evidence_total=mentioning,
                evidence=tuple(evidence),
            )
        )

    frequencies.sort(key=lambda item: (-item.problem_share, -item.reviews_mentioning, item.aspect))
    problems = tuple(item for item in frequencies if item.problems)
    strengths = tuple(
        sorted(
            (item for item in frequencies if item.strengths),
            key=lambda item: (-item.strengths, item.aspect),
        )
    )

    dates = [review.review_date for review in reviews.values()]
    source_counts: dict[str, int] = {}
    for review in reviews.values():
        source_counts[review.source_title] = source_counts.get(review.source_title, 0) + 1

    sample = ReviewSample(
        reviews_total=total_reviews,
        sources=dict(sorted(source_counts.items())),
        date_from=min(dates) if dates else None,
        date_to=max(dates) if dates else None,
        synthetic=synthetic,
        filters=dict(filters or {}),
    )
    return IssueFrequencyReport(
        sample=sample,
        caveat=CAVEAT,
        problems=problems,
        strengths=strengths,
        aspects=tuple(frequencies),
    )
