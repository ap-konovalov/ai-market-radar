"""Показывает, по какой доле наших товаров хватает сведений о конкурентах."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.analytics.common import NO_PAIR, offer_issue
from app.catalog.taxonomy import TAXONOMY
from app.storage.repositories.catalog import CatalogOffer

CATEGORY_NAMES = {node["slug"]: node["name"] for node in TAXONOMY}


def category_name(slug: str | None) -> str:
    """Человекочитаемое имя подкатегории; неизвестный slug показывается как есть."""
    if slug is None:
        return "без подкатегории"
    return CATEGORY_NAMES.get(slug, slug)


@dataclass(frozen=True)
class CoverageGroup:
    """Одна подкатегория: сколько своих товаров и у скольких нашлось сравнение."""

    slug: str | None
    name: str
    own_total: int
    covered: int

    @property
    def rate(self) -> float:
        """Считает долю наших товаров, по которым хватает данных конкурентов."""
        return round(self.covered / self.own_total * 100, 1) if self.own_total else 0.0


@dataclass(frozen=True)
class ProductCoverage:
    """Доля своих товаров с достаточным числом сопоставимых конкурентных предложений."""

    own_total: int
    covered: int
    rate: float
    threshold: int
    by_category: tuple[CoverageGroup, ...] = field(default_factory=tuple)


def compute_coverage(
    offers: list[CatalogOffer],
    *,
    now: datetime,
    ttl_days: int = 7,
    min_competitor_offers: int = 1,
) -> ProductCoverage:
    """Считает покрытие по своим товарам: сравнение возможно, если конкурентов не меньше порога.

    В знаменателе — свои карточки, в числителе — те, у которых после отсева (устаревшие,
    «от», неизвестная цена, без подтверждённого сопоставления) осталось достаточно конкурентов.
    Товар без пары не выбрасывается из знаменателя: он и есть «непокрытый».
    """
    cutoff = now - timedelta(days=ttl_days)
    grouped: dict[str, list[CatalogOffer]] = {}
    for offer in offers:
        grouped.setdefault(offer.product_key, []).append(offer)

    own_keys = [
        key for key, group in grouped.items() if any(o.source_role == "own" for o in group)
    ]
    covered_keys: set[str] = set()
    per_category: dict[str | None, list[str]] = {}
    for key in own_keys:
        group = grouped[key]
        own = next(offer for offer in group if offer.source_role == "own")
        per_category.setdefault(own.category_slug, []).append(key)
        if key.startswith("listing:") or not own.product_confirmed:
            continue
        competitor_group = [o for o in group if o.source_role == "competitor"]
        usable = [o for o in competitor_group if offer_issue(o, cutoff) is None]
        if len(usable) >= min_competitor_offers and len({o.currency for o in group}) == 1:
            covered_keys.add(key)

    by_category = tuple(
        CoverageGroup(
            slug=slug,
            name=category_name(slug),
            own_total=len(keys),
            covered=sum(1 for key in keys if key in covered_keys),
        )
        for slug, keys in sorted(per_category.items(), key=lambda item: (item[0] or ""))
    )
    covered = len(covered_keys)
    return ProductCoverage(
        own_total=len(own_keys),
        covered=covered,
        rate=round(covered / len(own_keys) * 100, 1) if own_keys else 0.0,
        threshold=min_competitor_offers,
        by_category=by_category,
    )


def uncovered_reason(own_total: int, covered: int) -> str:
    """Пояснение к покрытию: пустое место в знаменателе — это и есть NO_PAIR."""
    return NO_PAIR if own_total > covered else ""
