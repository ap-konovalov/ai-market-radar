"""Собирает в одном ответе сравнение цен, ассортимента и их изменений."""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from app.analytics.assortment import GAP_CAVEAT, compute_assortment_gap
from app.analytics.common import OfferInfo, to_offer_info
from app.analytics.coverage import compute_coverage
from app.analytics.history import PriceChange, build_price_changes
from app.analytics.pricing import COMPARABLE_NOTE, compute_price_index
from app.storage.repositories.catalog import CatalogOffer


def _money(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _offer_dict(offer: OfferInfo) -> dict[str, Any]:
    """Предложение для ответа: по source_url в интерфейсе открывается источник."""
    return {
        "product_key": offer.product_key,
        "listing_id": offer.listing_id,
        "source_role": offer.source_role,
        "source_title": offer.source_title,
        "title": offer.title,
        "price": _money(offer.price),
        "currency": offer.currency,
        "price_type": offer.price_type.value,
        "availability": offer.availability.value,
        "production_time_days": offer.production_time_days,
        "captured_at": offer.captured_at,
        "source_url": offer.source_url,
        "fresh": offer.fresh,
    }


def _history_dict(change: PriceChange) -> dict[str, Any]:
    return {
        "listing_id": change.listing_id,
        "source_title": change.source_title,
        "title": change.title,
        "source_url": change.source_url,
        "changed": change.changed,
        "net_change": _money(change.net_change),
        "price_type_changed": change.price_type_changed,
        "points": [
            {
                "captured_at": point.captured_at,
                "price": _money(point.price),
                "price_type": point.price_type,
                "change": _money(point.change),
                "change_pct": point.change_pct,
            }
            for point in change.points
        ],
    }


def build_benchmark(
    *,
    project_id: uuid.UUID,
    offers: list[CatalogOffer],
    history: dict[uuid.UUID, list[tuple[datetime, Decimal | None, str]]],
    now: datetime,
    ttl_days: int,
    min_competitor_offers: int,
    history_days: int | None = None,
) -> dict[str, Any]:
    """Сравнивает цены, выбор товаров и изменения цен за период."""
    cutoff = now - timedelta(days=ttl_days)
    comparisons, skipped = compute_price_index(
        offers, now=now, ttl_days=ttl_days, min_competitor_offers=min_competitor_offers
    )
    coverage = compute_coverage(
        offers, now=now, ttl_days=ttl_days, min_competitor_offers=min_competitor_offers
    )
    gap = compute_assortment_gap(offers, now=now, ttl_days=ttl_days, min_competitors=2)

    history_from = now - timedelta(days=history_days) if history_days else None
    offers_by_listing = {offer.listing_id: offer for offer in offers if offer.listing_id}
    changes: list[PriceChange] = []
    for listing_id, raw in history.items():
        offer = offers_by_listing.get(listing_id)
        if offer is None:
            continue
        if history_from is not None:
            raw = [row for row in raw if row[0] >= history_from]
        if len(raw) < 2:
            continue
        changes.append(
            build_price_changes(
                listing_id=str(listing_id),
                source_title=offer.source_title,
                title=offer.title,
                source_url=offer.source_url,
                raw_history=raw,
            )
        )
    changes.sort(key=lambda change: (-abs(change.net_change or Decimal(0)), change.title))

    stale_count = sum(len(item.stale_offers) for item in comparisons) + sum(
        len(item.stale_offers) for item in skipped
    )
    comparable = sum(1 for item in comparisons if item.relation == "comparable")
    single_source = sum(1 for item in comparisons if item.single_source)

    return {
        "project_id": project_id,
        "generated_at": now,
        "settings": {
            "price_ttl_days": ttl_days,
            "min_competitor_offers": min_competitor_offers,
            "stale_cutoff": cutoff,
            "comparable_note": COMPARABLE_NOTE,
            "assortment_caveat": GAP_CAVEAT,
        },
        "summary": {
            "compared": len(comparisons),
            "skipped": len(skipped),
            "comparable": comparable,
            "exact": len(comparisons) - comparable,
            "single_source": single_source,
            "stale_offers": stale_count,
            "price_changes": sum(1 for change in changes if change.changed),
            "coverage_rate": coverage.rate,
        },
        "price": [
            {
                "product_key": item.product_key,
                "title": item.own_offer.title,
                "category_slug": item.category_slug,
                "relation": item.relation,
                "relation_note": item.relation_note,
                "own_price": _money(item.own_price),
                "competitor_prices": [_money(price) for price in item.competitor_prices],
                "median_competitor_price": _money(item.median_competitor_price),
                "min_competitor_price": _money(item.min_competitor_price),
                "max_competitor_price": _money(item.max_competitor_price),
                "index": float(item.index),
                "position": item.position,
                "single_source": item.single_source,
                "own_production_time_days": item.own_production_time_days,
                "competitor_production_time_days": list(item.competitor_production_time_days),
                "evidence_ids": list(item.evidence_ids),
                "own_offer": _offer_dict(item.own_offer),
                "competitor_offers": [_offer_dict(offer) for offer in item.competitor_offers],
            }
            for item in comparisons
        ],
        "skipped": [
            {
                "product_key": item.product_key,
                "title": item.title,
                "category_slug": item.category_slug,
                "reason": item.reason,
                "reason_code": item.reason_code,
                "own_offer": _offer_dict(item.own_offer) if item.own_offer else None,
                "competitor_offers": [_offer_dict(offer) for offer in item.competitor_offers],
                "stale_offers": [_offer_dict(offer) for offer in item.stale_offers],
            }
            for item in skipped
        ],
        "coverage": {
            "own_total": coverage.own_total,
            "covered": coverage.covered,
            "rate": coverage.rate,
            "threshold": coverage.threshold,
            "by_category": [
                {
                    "slug": group.slug,
                    "name": group.name,
                    "own_total": group.own_total,
                    "covered": group.covered,
                    "rate": group.rate,
                }
                for group in coverage.by_category
            ],
        },
        "assortment": {
            "threshold": gap.threshold,
            "caveat": gap.caveat,
            "categories": [
                {
                    "kind": item.kind,
                    "key": item.key,
                    "label": item.label,
                    "competitors": list(item.competitors),
                    "competitor_count": item.competitor_count,
                    "min_price": _money(item.min_price),
                    "max_price": _money(item.max_price),
                    "examples": list(item.examples),
                }
                for item in gap.categories
            ],
            "products": [
                {
                    "kind": item.kind,
                    "key": item.key,
                    "label": item.label,
                    "competitors": list(item.competitors),
                    "competitor_count": item.competitor_count,
                    "min_price": _money(item.min_price),
                    "max_price": _money(item.max_price),
                    "examples": list(item.examples),
                }
                for item in gap.products
            ],
        },
        "history": [_history_dict(change) for change in changes],
    }


def listing_history(
    *,
    offer: CatalogOffer,
    raw_history: list[tuple[datetime, Decimal | None, str]],
    now: datetime,
    ttl_days: int,
) -> dict[str, Any]:
    """История одной карточки — для карточки товара на странице обзора."""
    change = build_price_changes(
        listing_id=str(offer.listing_id),
        source_title=offer.source_title,
        title=offer.title,
        source_url=offer.source_url,
        raw_history=raw_history,
    )
    payload = _history_dict(change)
    payload["latest_offer"] = _offer_dict(to_offer_info(offer, now - timedelta(days=ttl_days)))
    return payload
