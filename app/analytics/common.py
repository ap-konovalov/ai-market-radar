"""Содержит общие правила расчётов и объясняет, почему предложение нельзя сравнить."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from app.storage.models.enums import AvailabilityStatus, PriceType
from app.storage.repositories.catalog import CatalogOffer


NO_PAIR = "no_pair"
NOT_CONFIRMED = "not_confirmed"
STALE = "stale"
FROM_PRICE = "from_price"
MISSING_PRICE = "missing_price"
CURRENCY_MISMATCH = "currency_mismatch"
TOO_FEW_COMPETITORS = "too_few_competitors"


def ensure_utc(moment: datetime) -> datetime:
    """Добавляет пояс времени, если база данных вернула его без указания часового пояса."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def offer_issue(offer: CatalogOffer, cutoff: datetime) -> tuple[str, str] | None:
    """Код и текст причины, по которой предложение не участвует в сравнении."""
    if offer.price is None:
        return MISSING_PRICE, "цена неизвестна"
    if offer.price_type not in {PriceType.REGULAR, PriceType.SALE}:
        return FROM_PRICE, f"цена типа {offer.price_type.value} не сравнивается"
    if ensure_utc(offer.captured_at) < cutoff:
        return STALE, "цена устарела"
    return None


@dataclass(frozen=True)
class OfferInfo:
    """Предложение, как его видит интерфейс: цена, свежесть и ссылка на источник."""

    product_key: str
    listing_id: str
    source_role: str
    source_title: str
    title: str
    price: Decimal | None
    currency: str
    price_type: PriceType
    availability: AvailabilityStatus
    production_time_days: int | None
    captured_at: datetime
    source_url: str
    fresh: bool


def to_offer_info(offer: CatalogOffer, cutoff: datetime) -> OfferInfo:
    """Преобразует предложение в данные для ответа сервера и таблицы интерфейса."""
    return OfferInfo(
        product_key=offer.product_key,
        listing_id=str(offer.listing_id) if offer.listing_id else "",
        source_role=offer.source_role,
        source_title=offer.source_title,
        title=offer.title,
        price=offer.price,
        currency=offer.currency,
        price_type=offer.price_type,
        availability=offer.availability,
        production_time_days=offer.production_time_days,
        captured_at=offer.captured_at,
        source_url=offer.source_url,
        fresh=offer_issue(offer, cutoff) is None,
    )
