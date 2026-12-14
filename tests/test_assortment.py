"""Ассортиментный разрыв: только сигнал, с оговоркой и без «возможности»."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.analytics.assortment import GAP_CAVEAT, compute_assortment_gap
from app.storage.models.enums import AvailabilityStatus, PriceType
from app.storage.repositories.catalog import CatalogOffer

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _offer(
    *,
    role: str,
    source_title: str,
    category_slug: str | None,
    config: dict | None = None,
    price: str = "100.00",
    days_ago: int = 0,
    price_type: PriceType = PriceType.REGULAR,
) -> CatalogOffer:
    return CatalogOffer(
        product_key="product:" + uuid.uuid4().hex,
        source_role=role,
        price=Decimal(price),
        currency="RUB",
        price_type=price_type,
        captured_at=NOW - timedelta(days=days_ago),
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=7,
        source_url=f"http://example/{source_title}/1",
        snapshot_id=uuid.uuid4(),
        listing_id=uuid.uuid4(),
        source_title=source_title,
        title="Товар",
        category_slug=category_slug,
        config=config or {},
    )


RC1 = {"product_type": "photo_album", "format": "A4", "volume_pages": 40, "personalization": "none"}

OWN = {"product_type": "photo_album", "format": "A4", "volume_pages": 80, "personalization": "none"}


def test_category_gap_needs_two_competitors() -> None:
    """Подкатегория без своих товаров у одного конкурента — ещё не разрыв."""
    offers = [
        _offer(role="competitor", source_title="A", category_slug="coin_sheets"),
        _offer(role="competitor", source_title="B", category_slug="coin_sheets"),
        _offer(role="competitor", source_title="C", category_slug="photo_frame"),
    ]

    gap = compute_assortment_gap(offers, now=NOW, min_competitors=2)

    slugs = [item.key for item in gap.categories]
    assert slugs == ["coin_sheets"]


def test_category_present_in_own_store_is_not_a_gap() -> None:
    """Если своя подкатегория есть, разрыва по ней нет."""
    offers = [
        _offer(role="own", source_title="Свой", category_slug="photo_album"),
        _offer(role="competitor", source_title="A", category_slug="photo_album"),
        _offer(role="competitor", source_title="B", category_slug="photo_album"),
    ]

    gap = compute_assortment_gap(offers, now=NOW, min_competitors=2)

    assert gap.categories == ()


def test_product_configuration_gap() -> None:
    """Конфигурация у двух конкурентов, но не у нас — разрыв второго уровня."""
    offers = [
        _offer(role="own", source_title="Свой", category_slug="photo_album", config=OWN),
        _offer(role="competitor", source_title="A", category_slug="photo_album", config=RC1),
        _offer(role="competitor", source_title="B", category_slug="photo_album", config=RC1),
    ]

    gap = compute_assortment_gap(offers, now=NOW, min_competitors=2)

    (item,) = gap.products
    assert item.competitor_count == 2
    assert set(item.competitors) == {"A", "B"}
    assert item.min_price == item.max_price == Decimal("100.00")


def test_stale_competitor_price_is_not_a_gap() -> None:
    """Устаревшее предложение не доказывает, что позиция ещё в продаже."""
    offers = [
        _offer(role="competitor", source_title="A", category_slug="photo_frame", days_ago=10),
        _offer(role="competitor", source_title="B", category_slug="photo_frame", days_ago=10),
    ]

    gap = compute_assortment_gap(offers, now=NOW, min_competitors=2, ttl_days=7)

    assert gap.categories == ()


def test_from_price_is_not_a_gap_signal() -> None:
    """Цена «от…» не годится для сравнения — предложение не попадает в разрыв."""
    offers = [
        _offer(
            role="competitor",
            source_title="A",
            category_slug="photo_frame",
            price_type=PriceType.FROM,
        ),
        _offer(
            role="competitor",
            source_title="B",
            category_slug="photo_frame",
            price_type=PriceType.FROM,
        ),
    ]

    gap = compute_assortment_gap(offers, now=NOW, min_competitors=2)

    assert gap.categories == ()


def test_gap_carries_caveat() -> None:
    """Оговорка «сигнал, а не рыночная возможность» едет вместе с результатом."""
    gap = compute_assortment_gap([], now=NOW)

    assert gap.caveat == GAP_CAVEAT
    assert "не доказанная рыночная возможность" in gap.caveat
