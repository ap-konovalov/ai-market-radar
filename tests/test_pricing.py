"""Price Index: формула и все условия отказа из ."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.analytics.pricing import compute_price_index
from app.storage.models.enums import AvailabilityStatus, PriceType
from app.storage.repositories.catalog import CatalogOffer

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def _offer(
    *,
    key: str = "4601234567890",
    role: str = "own",
    price: str | None = "100.00",
    currency: str = "RUB",
    price_type: PriceType = PriceType.REGULAR,
    days_ago: int = 0,
    production_time_days: int | None = 7,
) -> CatalogOffer:
    return CatalogOffer(
        product_key=key,
        source_role=role,
        price=Decimal(price) if price else None,
        currency=currency,
        price_type=price_type,
        captured_at=NOW - timedelta(days=days_ago),
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=production_time_days,
        source_url="http://example/p/1",
        snapshot_id=uuid.uuid4(),
    )


def test_index_is_own_over_median() -> None:
    """100 против медианы 80 и 120 = 100 → индекс 100."""
    offers = [
        _offer(price="100.00"),
        _offer(role="competitor", price="80.00"),
        _offer(role="competitor", price="120.00"),
    ]

    comparisons, skipped = compute_price_index(offers, now=NOW)

    assert skipped == []
    (comparison,) = comparisons
    assert comparison.median_competitor_price == Decimal("100")
    assert comparison.index == Decimal("100.00")
    assert comparison.single_source is False


def test_single_competitor_is_flagged() -> None:
    """Одно предложение: индекс считается, но помечается «по одному источнику»."""
    offers = [_offer(price="110.00"), _offer(role="competitor", price="100.00")]

    (comparison,), _ = compute_price_index(offers, now=NOW)

    assert comparison.index == Decimal("110.00")
    assert comparison.single_source is True


def test_no_competitor_is_skipped() -> None:
    """Без конкурента сравнивать не с чем."""
    _, skipped = compute_price_index([_offer()], now=NOW)

    assert skipped[0].reason == "нет пары «свой ↔ конкурент»"


def test_matched_product_without_own_offer_is_skipped() -> None:
    """Товар есть только у конкурентов — это ассортиментный разрыв, не цена."""
    _, skipped = compute_price_index([_offer(role="competitor")], now=NOW)

    assert skipped[0].reason == "нет пары «свой ↔ конкурент»"


def test_unmatched_listing_is_skipped() -> None:
    """Карточка без GTIN не участвует: сравнение разных изделий запрещено."""
    offers = [_offer(key="listing:abc"), _offer(key="listing:abc", role="competitor")]

    _, skipped = compute_price_index(offers, now=NOW)

    assert skipped[0].reason == "нет пары «свой ↔ конкурент»"


def test_currency_mismatch_is_skipped() -> None:
    """Две валюты — конвертации в MVP нет (D-002)."""
    offers = [_offer(), _offer(role="competitor", currency="USD")]

    _, skipped = compute_price_index(offers, now=NOW)

    assert skipped[0].reason == "currency_mismatch"


def test_stale_price_is_skipped() -> None:
    """Цена старше TTL не участвует."""
    offers = [_offer(days_ago=10), _offer(role="competitor")]

    _, skipped = compute_price_index(offers, now=NOW, ttl_days=7)

    assert skipped[0].reason == "цена устарела"


def test_from_price_is_skipped() -> None:
    """Цена «от…» без привязки к комплектации не сравнивается."""
    offers = [_offer(price_type=PriceType.FROM), _offer(role="competitor")]

    _, skipped = compute_price_index(offers, now=NOW)

    assert "не сравнивается" in skipped[0].reason


def test_missing_price_is_skipped() -> None:
    """Нет числа — нет индекса; ноль вместо «неизвестно» не подставляется."""
    offers = [_offer(price=None), _offer(role="competitor")]

    _, skipped = compute_price_index(offers, now=NOW)

    assert skipped[0].reason == "цена неизвестна"


def test_production_time_is_carried_into_comparison() -> None:
    """Срок изготовления идёт в отчёт рядом с индексом."""
    offers = [
        _offer(production_time_days=7),
        _offer(role="competitor", production_time_days=14),
    ]

    (comparison,), _ = compute_price_index(offers, now=NOW)

    assert comparison.own_production_time_days == 7
    assert comparison.competitor_production_time_days == (14,)


def test_min_max_and_position_are_computed() -> None:
    """min/median/max конкурентов и позиция своей цены (Price Position)."""
    offers = [
        _offer(price="100.00"),
        _offer(role="competitor", price="80.00"),
        _offer(role="competitor", price="120.00"),
    ]

    (comparison,), _ = compute_price_index(offers, now=NOW)

    assert comparison.min_competitor_price == Decimal("80")
    assert comparison.max_competitor_price == Decimal("120")
    assert comparison.median_competitor_price == Decimal("100")
    assert comparison.position == "at_median"


def test_position_above_and_below_median() -> None:
    """Выше/ниже медианы определяется по индексу с допуском 2%."""
    above, _ = compute_price_index(
        [_offer(price="130.00"), _offer(role="competitor", price="100.00")], now=NOW
    )
    below, _ = compute_price_index(
        [_offer(price="80.00"), _offer(role="competitor", price="100.00")], now=NOW
    )

    assert above[0].position == "above_median"
    assert below[0].position == "below_median"


def test_comparable_relation_is_labelled() -> None:
    """Comparable подписывается оговоркой, exact — «точное совпадение»."""
    comparable = CatalogOffer(
        product_key="product:1",
        source_role="own",
        price=Decimal("100"),
        currency="RUB",
        price_type=PriceType.REGULAR,
        captured_at=NOW,
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=7,
        source_url="http://example/1",
        snapshot_id=uuid.uuid4(),
        match_relation="comparable",
    )
    exact = _offer(price="100.00")

    (comp,), _ = compute_price_index(
        [comparable, _offer(key="product:1", role="competitor", price="100.00")], now=NOW
    )
    (exact_item,), _ = compute_price_index(
        [exact, _offer(role="competitor", price="100.00")], now=NOW
    )

    assert comp.relation == "comparable"
    assert "сопоставимых конфигураций" in comp.relation_note
    assert exact_item.relation == "exact"
    assert "точное совпадение" in exact_item.relation_note


def test_stale_offer_is_kept_and_marked() -> None:
    """Устаревшая цена помечается в stale_offers, а не исчезает молча."""
    offers = [_offer(days_ago=10), _offer(role="competitor", price="100.00")]

    _, skipped = compute_price_index(offers, now=NOW, ttl_days=7)

    assert skipped[0].reason_code == "stale"
    assert len(skipped[0].stale_offers) == 1
    assert skipped[0].stale_offers[0].fresh is False


def test_reason_codes_are_structured() -> None:
    """Причина отказа приходит с кодом: интерфейс группирует, человек читает текст."""
    _, skipped = compute_price_index(
        [_offer(), _offer(role="competitor", currency="USD")], now=NOW
    )

    assert skipped[0].reason_code == "currency_mismatch"


def test_offers_carry_source_links() -> None:
    """По каждому предложению открывается источник: URL и источник идут в результат."""
    own = CatalogOffer(
        product_key="product:1",
        source_role="own",
        price=Decimal("100"),
        currency="RUB",
        price_type=PriceType.REGULAR,
        captured_at=NOW,
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=7,
        source_url="http://own/1",
        snapshot_id=uuid.uuid4(),
        listing_id=uuid.uuid4(),
        source_title="Свой магазин",
        title="Альбом",
    )

    (comparison,), _ = compute_price_index(
        [own, _offer(key="product:1", role="competitor", price="120.00")], now=NOW
    )

    assert comparison.own_offer.source_url == "http://own/1"
    assert comparison.own_offer.source_title == "Свой магазин"
    assert comparison.competitor_offers[0].source_url == "http://example/p/1"
