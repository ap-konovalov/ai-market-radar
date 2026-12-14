"""История цен: изменения между снимками, смена типа цены и итог периода."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.analytics.history import build_price_changes

START = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def test_history_diff_between_snapshots() -> None:
    """Два снимка: второй получает разницу к первому и процент."""
    raw = [
        (START, Decimal("12900.00"), "regular"),
        (START + timedelta(days=1), Decimal("13400.00"), "regular"),
    ]

    change = build_price_changes(
        listing_id="l1", source_title="Свой", title="Альбом", source_url="http://x/1",
        raw_history=raw,
    )

    assert change.changed is True
    assert change.points[1].change == Decimal("500.00")
    assert change.points[1].change_pct == 3.88
    assert change.net_change == Decimal("500.00")


def test_first_snapshot_has_no_change() -> None:
    """Первый снимок — точка отсчёта: сравнивать не с чем."""
    raw = [(START, Decimal("100.00"), "regular")]

    change = build_price_changes(
        listing_id="l1", source_title="Свой", title="Альбом", source_url="http://x/1",
        raw_history=raw,
    )

    assert change.points[0].change is None
    assert change.changed is False
    assert change.net_change is None


def test_price_type_change_is_marked() -> None:
    """Переход «regular → from» помечается: это разные величины, а не рост цены."""
    raw = [
        (START, Decimal("100.00"), "regular"),
        (START + timedelta(days=1), Decimal("100.00"), "from"),
    ]

    change = build_price_changes(
        listing_id="l1", source_title="К", title="Альбом", source_url="http://x/1",
        raw_history=raw,
    )

    assert change.price_type_changed is True
    assert change.changed is False  # само значение не менялось


def test_no_price_snapshot_does_not_break_chain() -> None:
    """Снимок с пустой ценой пропускается как значение, предыдущая цена сохраняется."""
    raw = [
        (START, Decimal("100.00"), "regular"),
        (START + timedelta(days=1), None, "unknown"),
        (START + timedelta(days=2), Decimal("110.00"), "regular"),
    ]

    change = build_price_changes(
        listing_id="l1", source_title="К", title="Альбом", source_url="http://x/1",
        raw_history=raw,
    )

    assert change.points[2].previous_price == Decimal("100.00")
    assert change.points[2].change == Decimal("10.00")
    assert change.net_change == Decimal("10.00")
