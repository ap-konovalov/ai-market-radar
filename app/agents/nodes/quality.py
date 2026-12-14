"""Проверяет, хватает ли данных для надёжных выводов."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.agents.schema import DataCheck, DataQualitySummary
from app.agents.state import AgentState
from app.analytics.common import offer_issue
from app.analytics.pricing import compute_price_index
from app.core.tracing import NullTracer
from app.storage.models import Review
from app.storage.repositories import catalog as catalog_repo

MIN_COMPARED = 1
MIN_COVERAGE_RATE = 50.0
MAX_STALE_SHARE = 0.4
MIN_REVIEWS = 1


def _review_total(db, project_id) -> int:
    return int(
        db.scalar(select(func.count(Review.id)).where(Review.project_id == project_id)) or 0
    )


def evaluate_quality(
    db,
    project_id,
    *,
    now: datetime,
    ttl_days: int,
    min_competitor_offers: int,
    need_prices: bool,
    need_reviews: bool,
) -> DataQualitySummary:
    """Проверяет собранные данные и решает, можно ли на их основе делать выводы."""
    offers = catalog_repo.latest_offers(db, project_id)
    comparisons, skipped = compute_price_index(
        offers, now=now, ttl_days=ttl_days, min_competitor_offers=min_competitor_offers
    )
    cutoff = now - timedelta(days=ttl_days)
    fresh = sum(1 for offer in offers if offer_issue(offer, cutoff) is None)
    stale_share = round(1 - fresh / len(offers), 2) if offers else 1.0
    compared = len(comparisons)
    reviews_total = _review_total(db, project_id)

    own_keys = {offer.product_key for offer in offers if offer.source_role == "own"}
    coverage_rate = (
        round(compared / len(own_keys) * 100, 1) if own_keys else 0.0
    )

    checks: list[DataCheck] = []
    missing: list[str] = []

    if need_prices:
        checks.append(
            DataCheck(
                name="compared_pairs",
                ok=compared >= MIN_COMPARED,
                value=float(compared),
                threshold=float(MIN_COMPARED),
                note=f"сопоставленных пар цен: {compared}, пропущено карточек: {len(skipped)}",
            )
        )
        if compared < MIN_COMPARED:
            missing.append("нет ни одной сопоставленной пары «свой ↔ конкурент» с ценой")
        checks.append(
            DataCheck(
                name="coverage_rate",
                ok=coverage_rate >= MIN_COVERAGE_RATE,
                value=coverage_rate,
                threshold=MIN_COVERAGE_RATE,
                note=f"покрытие своих товаров сравнимыми конкурентами: {coverage_rate}%",
            )
        )
        if coverage_rate < MIN_COVERAGE_RATE:
            missing.append(
                f"покрытие {coverage_rate}% ниже порога {MIN_COVERAGE_RATE}%: "
                "сравнивать почти нечего"
            )
        checks.append(
            DataCheck(
                name="freshness",
                ok=stale_share <= MAX_STALE_SHARE,
                value=stale_share,
                threshold=MAX_STALE_SHARE,
                note=f"доля устаревших снимков цен: {int(stale_share * 100)}%",
            )
        )
        if stale_share > MAX_STALE_SHARE:
            missing.append("больше 40% цен устарели: обновите сбор перед выводом")

    if need_reviews:
        checks.append(
            DataCheck(
                name="reviews_total",
                ok=reviews_total >= MIN_REVIEWS,
                value=float(reviews_total),
                threshold=float(MIN_REVIEWS),
                note=f"отзывов в базе проекта: {reviews_total}",
            )
        )
        if reviews_total < MIN_REVIEWS:
            missing.append("отзывов нет: соберите их перед анализом клиентов")

    
    deduped = list(dict.fromkeys(missing))
    return DataQualitySummary(
        passed=not deduped,
        checks=checks,
        missing=deduped,
        total_offers=len(offers),
        fresh_offers=fresh,
        compared=compared,
        reviews_total=reviews_total,
        stale_share=stale_share,
    )


def data_quality_gate(state: AgentState) -> dict:
    """Продолжает анализ, если данных хватает, иначе сообщает, чего не хватает."""
    tracer = state.tracer or NullTracer()
    plan = state.plan
    toolbox = state.toolbox
    if toolbox is None:
        return {"data_quality": DataQualitySummary(passed=False, missing=["нет доступа к данным"])}
    if plan is None:
        return {"data_quality": DataQualitySummary(passed=False, missing=["план не построен"])}
    with tracer.node("data_quality_gate", input={"need_prices": plan.need_prices}) as span:
        report = evaluate_quality(
            toolbox.db,
            toolbox.project_id,
            now=datetime.now(UTC),
            ttl_days=toolbox.ttl_days,
            min_competitor_offers=toolbox.min_competitor_offers,
            need_prices=plan.need_prices,
            need_reviews=plan.need_reviews,
        )
        span.update(output={"passed": report.passed, "missing": report.missing})
    return {"data_quality": report}
