"""Product Coverage: доля своих товаров, у которых есть достаточно конкурентов."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.analytics.coverage import compute_coverage
from app.storage.models.enums import AvailabilityStatus, PriceType
from app.storage.repositories.catalog import CatalogOffer

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _offer(
    *,
    key: str,
    role: str,
    price: str | None = "100.00",
    days_ago: int = 0,
    category_slug: str | None = "photo_album",
    price_type: PriceType = PriceType.REGULAR,
    confirmed: bool = True,
    currency: str = "RUB",
) -> CatalogOffer:
    return CatalogOffer(
        product_key=key,
        source_role=role,
        price=Decimal(price) if price else None,
        currency=currency,
        price_type=price_type,
        captured_at=NOW - timedelta(days=days_ago),
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=7,
        source_url="http://example/p/1",
        snapshot_id=uuid.uuid4(),
        product_confirmed=confirmed,
        listing_id=uuid.uuid4(),
        source_title="Источник",
        title="Товар",
        category_slug=category_slug,
    )


def test_coverage_counts_only_own_products() -> None:
    """В знаменателе — свои карточки; конкурент сам по себе покрытием не считается."""
    offers = [
        _offer(key="product:1", role="own"),
        _offer(key="product:1", role="competitor"),
        _offer(key="product:2", role="competitor"),
    ]

    coverage = compute_coverage(offers, now=NOW)

    assert coverage.own_total == 1
    assert coverage.covered == 1
    assert coverage.rate == 100.0


def test_coverage_drops_unmatched_and_stale() -> None:
    """Товар без подтверждения или со старой ценой конкурента — не покрыт."""
    offers = [
        _offer(key="product:1", role="own"),
        _offer(key="product:1", role="competitor", days_ago=10),
        _offer(key="product:2", role="own", confirmed=False),
        _offer(key="product:2", role="competitor"),
        _offer(key="product:3", role="own"),
        _offer(key="product:3", role="competitor"),
    ]

    coverage = compute_coverage(offers, now=NOW, ttl_days=7)

    assert coverage.own_total == 3
    assert coverage.covered == 1
    assert coverage.rate == 33.3


def test_coverage_respects_min_competitor_offers() -> None:
    """Порог MIN_COMPETITOR_OFFERS из конфига: одного конкурента при пороге 2 мало."""
    offers = [
        _offer(key="product:1", role="own"),
        _offer(key="product:1", role="competitor"),
    ]

    assert compute_coverage(offers, now=NOW, min_competitor_offers=2).covered == 0
    assert compute_coverage(offers, now=NOW, min_competitor_offers=1).covered == 1


def test_coverage_groups_by_category() -> None:
    """Покрытие раскладывается по подкатегориям: видно, где разрыв больше."""
    offers = [
        _offer(key="product:1", role="own", category_slug="photo_album"),
        _offer(key="product:1", role="competitor", category_slug="photo_album"),
        _offer(key="product:2", role="own", category_slug="family_book"),
    ]

    coverage = compute_coverage(offers, now=NOW)

    by_slug = {group.slug: group for group in coverage.by_category}
    assert by_slug["photo_album"].covered == 1
    assert by_slug["family_book"].covered == 0
    assert by_slug["family_book"].own_total == 1


def test_from_price_does_not_cover_product() -> None:
    """Цена «от…» не доказывает сравнение: товар остаётся непокрытым."""
    offers = [
        _offer(key="product:1", role="own"),
        _offer(key="product:1", role="competitor", price_type=PriceType.FROM),
    ]

    assert compute_coverage(offers, now=NOW).covered == 0
