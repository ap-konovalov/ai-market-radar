"""Находит товары, которые продают конкуренты, но которых нет в нашем магазине."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from app.analytics.common import offer_issue
from app.analytics.coverage import category_name
from app.storage.repositories.catalog import CatalogOffer

GAP_CAVEAT = (
    "разрыв ассортимента — это сигнал, а не доказанная рыночная возможность: "
    "спрос, маржа, поставка и релевантность категории требуют отдельной проверки"
)


@dataclass(frozen=True)
class GapItem:
    """Подкатегория или конфигурация, которой нет у нас, но есть у конкурентов."""

    kind: str
    key: str
    label: str
    competitors: tuple[str, ...]
    competitor_count: int
    min_price: Decimal | None
    max_price: Decimal | None
    examples: tuple[dict[str, str], ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class AssortmentGap:
    """Итог: разрывы по подкатегориям и по конфигурациям, плюс оговорка."""

    threshold: int
    categories: tuple[GapItem, ...]
    products: tuple[GapItem, ...]
    caveat: str = GAP_CAVEAT


CONFIG_LABELS = {
    "product_type": "тип",
    "format": "формат",
    "cover_material": "материал",
    "volume_pages": "объём",
    "personalization": "персонализация",
}

VALUE_LABELS = {
    "photo_album": "фотоальбом",
    "family_book": "родовая книга",
    "photo_book": "фотокнига",
    "coin_album": "папка для монет",
    "document_folder": "папка для бумаг",
    "photo_frame": "фоторамка",
    "case_packaging": "футляр",
    "coin_sheets": "листы для монет",
    "natural_leather": "натуральная кожа",
    "none": "без персонализации",
    "name_or_monogram": "имя или монограмма",
}


def _signature(offer: CatalogOffer) -> tuple | None:
    """Ключ конфигурации, по которому товары конкурентов считаются одной позицией."""
    config = offer.config or {}
    keys = ("product_type", "format", "volume_pages", "personalization")
    values = tuple(config.get(name) for name in keys)
    if not values[0]:
        return None
    return values


def _signature_label(signature: tuple) -> str:
    parts = []
    for name, value in zip(
        ("product_type", "format", "volume_pages", "personalization"), signature, strict=True
    ):
        if value in (None, ""):
            continue
        shown = VALUE_LABELS.get(str(value), value)
        parts.append(f"{CONFIG_LABELS[name]} {shown}")
    return ", ".join(parts) or "без конфигурации"


def _item(
    *,
    kind: str,
    key: str,
    label: str,
    offers: list[CatalogOffer],
    competitor_titles: dict[str, str],
) -> GapItem:
    prices = [offer.price for offer in offers if offer.price is not None]
    sources = sorted(
        {competitor_titles.get(offer.source_title, offer.source_title) for offer in offers}
    )
    examples = tuple(
        {
            "title": offer.title,
            "source": competitor_titles.get(offer.source_title, offer.source_title),
            "price": str(offer.price) if offer.price is not None else "",
            "url": offer.source_url,
        }
        for offer in offers[:5]
    )
    return GapItem(
        kind=kind,
        key=key,
        label=label,
        competitors=tuple(sources),
        competitor_count=len(sources),
        min_price=min(prices) if prices else None,
        max_price=max(prices) if prices else None,
        examples=examples,
    )


def compute_assortment_gap(
    offers: list[CatalogOffer],
    *,
    now: datetime,
    ttl_days: int = 7,
    min_competitors: int = 2,
) -> AssortmentGap:
    """Считает разрыв на уровне подкатегорий и конфигураций.

    В расчёт идут только свежие предложения конкурентов: устаревшая цена не доказывает,
    что позиция ещё в продаже.
    """
    cutoff = now - timedelta(days=ttl_days)
    fresh = [offer for offer in offers if offer_issue(offer, cutoff) is None]
    competitor_titles = {offer.source_title: offer.source_title for offer in offers}

    own_categories = {o.category_slug for o in fresh if o.source_role == "own" and o.category_slug}
    own_signatures = {_signature(o) for o in fresh if o.source_role == "own"} - {None}

    by_category: dict[str, list[CatalogOffer]] = {}
    by_signature: dict[tuple, list[CatalogOffer]] = {}
    for offer in fresh:
        if offer.source_role != "competitor":
            continue
        if offer.category_slug and offer.category_slug not in own_categories:
            by_category.setdefault(offer.category_slug, []).append(offer)
        signature = _signature(offer)
        if signature is not None and signature not in own_signatures:
            by_signature.setdefault(signature, []).append(offer)

    categories = []
    for slug, group in by_category.items():
        item = _item(
            kind="category",
            key=slug,
            label=category_name(slug),
            offers=group,
            competitor_titles=competitor_titles,
        )
        if item.competitor_count >= min_competitors:
            categories.append(item)

    products = []
    for signature, group in by_signature.items():
        item = _item(
            kind="product",
            key="|".join("" if value is None else str(value) for value in signature),
            label=_signature_label(signature),
            offers=group,
            competitor_titles=competitor_titles,
        )
        if item.competitor_count >= min_competitors:
            products.append(item)

    categories.sort(key=lambda item: (-item.competitor_count, item.key))
    products.sort(key=lambda item: (-item.competitor_count, item.key))
    return AssortmentGap(
        threshold=min_competitors,
        categories=tuple(categories),
        products=tuple(products),
    )
