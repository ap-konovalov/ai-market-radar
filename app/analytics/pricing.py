"""Считает, как цены нашего магазина соотносятся с ценами конкурентов."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from app.analytics.common import (
    CURRENCY_MISMATCH,
    NO_PAIR,
    NOT_CONFIRMED,
    TOO_FEW_COMPETITORS,
    OfferInfo,
    ensure_utc,
    offer_issue,
    to_offer_info,
)
from app.storage.repositories.catalog import CatalogOffer

COMPARABLE_NOTE = "сравнение сопоставимых конфигураций, не идентичных изделий"


@dataclass(frozen=True)
class PriceComparison:
    """Результат сравнения одного товара: индекс, позиция и всё, на чём это посчитано."""

    product_key: str
    own_price: Decimal
    competitor_prices: tuple[Decimal, ...]
    median_competitor_price: Decimal
    min_competitor_price: Decimal
    max_competitor_price: Decimal
    index: Decimal
    position: str
    single_source: bool
    own_production_time_days: int | None
    competitor_production_time_days: tuple[int | None, ...]
    evidence_ids: tuple[str, ...]
    relation: str
    relation_note: str
    own_offer: OfferInfo
    competitor_offers: tuple[OfferInfo, ...]
    stale_offers: tuple[OfferInfo, ...]
    category_slug: str | None = None


@dataclass(frozen=True)
class SkippedComparison:
    """Товар, для которого индекс не считается: код причины и текст по-человечески."""

    product_key: str
    reason: str
    reason_code: str
    title: str = ""
    category_slug: str | None = None
    own_offer: OfferInfo | None = None
    competitor_offers: tuple[OfferInfo, ...] = ()
    stale_offers: tuple[OfferInfo, ...] = ()


@dataclass(frozen=True)
class _SkipContext:
    """Всё для записи причины отказа по товару одной строкой — без замыканий в цикле."""

    product_key: str
    title: str
    category_slug: str | None
    own_info: OfferInfo | None
    competitor_infos: tuple[OfferInfo, ...]
    stale: tuple[OfferInfo, ...]

    def build(self, code: str, text: str) -> SkippedComparison:
        """Возвращает объяснение, почему предложение нельзя сравнить."""
        return SkippedComparison(
            product_key=self.product_key,
            reason=text,
            reason_code=code,
            title=self.title,
            category_slug=self.category_slug,
            own_offer=self.own_info,
            competitor_offers=self.competitor_infos,
            stale_offers=self.stale,
        )


def _position(
    index: Decimal, *, low: Decimal = Decimal("98"), high: Decimal = Decimal("102")
) -> str:
    """Положение своей цены относительно медианы: ниже, на уровне или выше.

    Индекс — точная арифметика (своя цена / медиана), поэтому «на уровне» — это
    действительно равенство с медианой; коридор ±2% отделяет его от округления.
    """
    if index < low:
        return "below_median"
    if index > high:
        return "above_median"
    return "at_median"


def _relation_label(offers: list[CatalogOffer]) -> tuple[str, str]:
    """Отношение сравниваемых товаров: exact или comparable, и подпись для отчёта."""
    relation = "exact"
    for offer in offers:
        if offer.match_relation == "comparable":
            relation = "comparable"
            break
    note = COMPARABLE_NOTE if relation == "comparable" else "точное совпадение по идентификатору"
    return relation, note


def compute_price_index(
    offers: list[CatalogOffer],
    *,
    now: datetime,
    ttl_days: int = 7,
    min_competitor_offers: int = 1,
) -> tuple[list[PriceComparison], list[SkippedComparison]]:
    """Считает index и позицию по каждому товару: own / median(competitors) × 100."""
    cutoff = now - timedelta(days=ttl_days)
    grouped: dict[str, list[CatalogOffer]] = {}
    for offer in offers:
        grouped.setdefault(offer.product_key, []).append(offer)

    comparisons: list[PriceComparison] = []
    skipped: list[SkippedComparison] = []
    for product_key, group in grouped.items():
        own = [offer for offer in group if offer.source_role == "own"]
        competitors = [offer for offer in group if offer.source_role == "competitor"]
        infos = {offer.snapshot_id: to_offer_info(offer, cutoff) for offer in group}
        stale = tuple(info for info in infos.values() if not info.fresh)
        context = _SkipContext(
            product_key=product_key,
            title=own[0].title if own else (group[0].title if group else ""),
            category_slug=next((o.category_slug for o in group if o.category_slug), None),
            own_info=infos[own[0].snapshot_id] if own else None,
            competitor_infos=tuple(infos[o.snapshot_id] for o in competitors),
            stale=stale,
        )

        if product_key.startswith("listing:") or not own or not competitors:
            skipped.append(context.build(NO_PAIR, "нет пары «свой ↔ конкурент»"))
            continue
        if not all(offer.product_confirmed for offer in group):
            
            skipped.append(context.build(NOT_CONFIRMED, "сопоставление не подтверждено"))
            continue

        issue = next((result for offer in group if (result := offer_issue(offer, cutoff))), None)
        if issue is not None:
            skipped.append(context.build(issue[0], issue[1]))
            continue
        currencies = {offer.currency for offer in group}
        if len(currencies) > 1:
            skipped.append(context.build(CURRENCY_MISMATCH, "currency_mismatch"))
            continue
        if len(competitors) < min_competitor_offers:
            skipped.append(context.build(TOO_FEW_COMPETITORS, "мало конкурентных предложений"))
            continue

        own_offer = own[0]
        competitor_prices = tuple(offer.price for offer in competitors if offer.price is not None)
        median_price = median(competitor_prices)
        index = (own_offer.price / median_price * Decimal(100)).quantize(Decimal("0.01"))
        relation, relation_note = _relation_label(group)
        comparisons.append(
            PriceComparison(
                product_key=product_key,
                own_price=own_offer.price,
                competitor_prices=competitor_prices,
                median_competitor_price=median_price,
                min_competitor_price=min(competitor_prices),
                max_competitor_price=max(competitor_prices),
                index=index,
                position=_position(index),
                single_source=len(competitor_prices) < 2,
                own_production_time_days=own_offer.production_time_days,
                competitor_production_time_days=tuple(
                    offer.production_time_days for offer in competitors
                ),
                evidence_ids=tuple(str(offer.snapshot_id) for offer in group),
                relation=relation,
                relation_note=relation_note,
                own_offer=infos[own_offer.snapshot_id],
                competitor_offers=tuple(infos[offer.snapshot_id] for offer in competitors),
                stale_offers=stale,
                category_slug=next(
                    (offer.category_slug for offer in group if offer.category_slug), None
                ),
            )
        )
    return comparisons, skipped


def stale_mark(offer: CatalogOffer, *, now: datetime, ttl_days: int = 7) -> bool:
    """Помечает старую цену, но сохраняет её в отчёте."""
    return ensure_utc(offer.captured_at) < now - timedelta(days=ttl_days)
