"""Сравнивает снимки одной карточки и показывает, как менялась цена."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class HistoryPoint:
    """Одно наблюдение цены: когда, сколько и к какому типу относится."""

    captured_at: datetime
    price: Decimal | None
    price_type: str
    previous_price: Decimal | None = None

    @property
    def change(self) -> Decimal | None:
        """Разница с прошлым снимком; None, если сравнивать не с чем."""
        if self.price is None or self.previous_price is None:
            return None
        return self.price - self.previous_price

    @property
    def change_pct(self) -> float | None:
        """Изменение в процентах к прошлому значению."""
        if self.change is None or not self.previous_price:
            return None
        return round(float(self.change / self.previous_price * 100), 2)


@dataclass(frozen=True)
class PriceChange:
    """История одной карточки и сводка изменений по ней."""

    listing_id: str
    source_title: str
    title: str
    source_url: str
    points: tuple[HistoryPoint, ...] = field(default_factory=tuple)

    @property
    def changed(self) -> bool:
        """Было ли хоть одно изменение цены, а не только первый снимок."""
        return any(point.change not in (None, Decimal(0)) for point in self.points)

    @property
    def net_change(self) -> Decimal | None:
        """Изменение между первым и последним снимком — итог периода."""
        prices = [point.price for point in self.points if point.price is not None]
        if len(prices) < 2:
            return None
        return prices[-1] - prices[0]

    @property
    def price_type_changed(self) -> bool:
        """Менялся ли тип цены: «от» вместо фактической — это другая величина."""
        return len({point.price_type for point in self.points}) > 1


def build_price_changes(
    *,
    listing_id: str,
    source_title: str,
    title: str,
    source_url: str,
    raw_history: list[tuple[datetime, Decimal | None, str]],
) -> PriceChange:
    """Собирает историю карточки: соседние точки получают предыдущую цену для разницы."""
    points: list[HistoryPoint] = []
    previous: Decimal | None = None
    for captured_at, price, price_type in raw_history:
        points.append(
            HistoryPoint(
                captured_at=captured_at,
                price=price,
                price_type=price_type,
                previous_price=previous,
            )
        )
        if price is not None:
            previous = price
    return PriceChange(
        listing_id=listing_id,
        source_title=source_title,
        title=title,
        source_url=source_url,
        points=tuple(points),
    )
