"""Review Issue Frequency: доли считает Python, выборка всегда рядом с числом."""

import uuid
from datetime import date

from app.reviews.frequency import compute_issue_frequency
from app.storage.models.enums import InsightType, ReviewAspect


def _review(review_id: uuid.UUID, *, title: str = "Свой магазин") -> object:
    from app.reviews.frequency import EvidenceReview

    return EvidenceReview(
        review_id=review_id,
        external_review_id=f"rv-{review_id.hex[:4]}",
        source_title=title,
        source_url=f"http://shop/catalog/a.html#review-{review_id.hex[:4]}",
        review_date=date(2026, 5, 1),
        rating=3,
        quote="",
    )


def _insight(
    review_id: uuid.UUID, aspect: ReviewAspect, insight_type: InsightType, quote: str
) -> tuple:
    return (review_id, aspect.value, "negative", insight_type.value, quote)


def test_problem_share_is_counted_over_reviews_not_mentions() -> None:
    """Знаменатель — число отзывов выборки: два аспекта в одном отзыве не удваивают долю."""
    ids = [uuid.uuid4() for _ in range(4)]
    reviews = {review_id: _review(review_id) for review_id in ids}
    insights = [
        _insight(ids[0], ReviewAspect.PACKAGING, InsightType.PROBLEM, "коробка помялась"),
        _insight(ids[0], ReviewAspect.PRICE, InsightType.PROBLEM, "дорого"),
        _insight(ids[1], ReviewAspect.PACKAGING, InsightType.PROBLEM, "плёнка порвана"),
        _insight(ids[2], ReviewAspect.PACKAGING, InsightType.STRENGTH, "упаковано отлично"),
    ]

    report = compute_issue_frequency(insights=insights, reviews=reviews, synthetic=True)

    packaging = next(item for item in report.aspects if item.aspect == "packaging")
    assert packaging.reviews_mentioning == 3
    assert packaging.problems == 2
    assert packaging.problem_share == 50.0
    assert report.sample.reviews_total == 4


def test_sample_is_always_present_and_described() -> None:
    """Размер и состав выборки идут в отчёт всегда: без них частота читается неверно."""
    ids = [uuid.uuid4() for _ in range(3)]
    reviews = {
        ids[0]: _review(ids[0], title="Свой магазин"),
        ids[1]: _review(ids[1], title="Артель"),
        ids[2]: _review(ids[2], title="Артель"),
    }
    insights = [_insight(ids[0], ReviewAspect.DELIVERY, InsightType.PROBLEM, "опоздали")]

    report = compute_issue_frequency(insights=insights, reviews=reviews, synthetic=True)

    assert report.sample.reviews_total == 3
    assert report.sample.sources == {"Артель": 2, "Свой магазин": 1}
    assert report.sample.synthetic is True
    assert "не доля всех покупателей" in report.caveat


def test_problems_and_strengths_are_split() -> None:
    """Проблемы и преимущества — разные списки: в интерфейсе они читаются по-разному.

    Аспект с перевесом негатива попадает в проблемы, с перевесом позитива — в преимущества;
    спорный (есть и то, и другое) виден в обоих списках, и это честно.
    """
    ids = [uuid.uuid4() for _ in range(3)]
    reviews = {review_id: _review(review_id) for review_id in ids}
    insights = [
        _insight(ids[0], ReviewAspect.LEATHER_QUALITY, InsightType.PROBLEM, "кожа тонкая"),
        _insight(ids[1], ReviewAspect.LEATHER_QUALITY, InsightType.PROBLEM, "кожа потёрлась"),
        _insight(ids[2], ReviewAspect.LEATHER_QUALITY, InsightType.STRENGTH, "кожа плотная"),
        _insight(ids[2], ReviewAspect.EMBOSSING_QUALITY, InsightType.STRENGTH, "тиснение чёткое"),
    ]

    report = compute_issue_frequency(insights=insights, reviews=reviews, synthetic=True)

    assert [item.aspect for item in report.problems] == ["leather_quality"]
    assert {item.aspect for item in report.strengths} == {
        "embossing_quality",
        "leather_quality",
    }
    leather = next(item for item in report.aspects if item.aspect == "leather_quality")
    assert leather.problems == 2 and leather.strengths == 1
    assert leather.is_problem and not leather.is_strength


def test_evidence_links_to_source_review() -> None:
    """У каждого аспекта есть ссылки на отзывы-основания: insight без источника не годится."""
    review_id = uuid.uuid4()
    reviews = {review_id: _review(review_id)}
    insights = [
        _insight(review_id, ReviewAspect.PRODUCTION_TIME, InsightType.PROBLEM, "ждали месяц")
    ]

    report = compute_issue_frequency(insights=insights, reviews=reviews, synthetic=True)

    item = report.problems[0]
    assert item.evidence_total == 1
    assert item.evidence[0].review_id == review_id
    assert item.evidence[0].source_url.endswith("#review-" + review_id.hex[:4])
    assert item.evidence[0].quote == "ждали месяц"


def test_empty_sample_does_not_divide_by_zero() -> None:
    """Пустая выборка даёт нули и оговорку, а не падение."""
    report = compute_issue_frequency(insights=[], reviews={}, synthetic=False)

    assert report.sample.reviews_total == 0
    assert report.aspects == ()
    assert report.caveat


def test_mentions_are_not_problems() -> None:
    """Нейтральное упоминание не делает аспект проблемой и не попадает в strengths."""
    review_id = uuid.uuid4()
    reviews = {review_id: _review(review_id)}
    insights = [(review_id, ReviewAspect.PRICE.value, "neutral", InsightType.MENTION.value, "")]

    report = compute_issue_frequency(insights=insights, reviews=reviews, synthetic=True)

    item = report.aspects[0]
    assert item.problems == 0 and item.strengths == 0
    assert report.problems == ()
