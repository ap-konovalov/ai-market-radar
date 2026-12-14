"""Описывает найденный товар и надёжность сведений о нём."""

from dataclasses import dataclass, field
from decimal import Decimal

from app.storage.models.enums import AvailabilityStatus, ExtractionMethod, PriceType

REQUIRED_FIELDS = ("title", "price", "currency", "availability")

TRACKED_FIELDS = (
    "title",
    "description",
    "brand",
    "gtin",
    "sku",
    "mpn",
    "category",
    "images",
    "price",
    "currency",
    "original_price",
    "availability",
    "production_time_days",
)

METHOD_CEILING = {
    ExtractionMethod.JSON_LD: Decimal("1.000"),
    ExtractionMethod.MICRODATA: Decimal("0.850"),
    ExtractionMethod.HTML: Decimal("0.600"),
    ExtractionMethod.MANUAL: Decimal("1.000"),
}

MISSING_FIELD_PENALTY = Decimal("0.150")


def score_confidence(method: ExtractionMethod, present: set[str]) -> Decimal:
    """Уверенность = потолок способа минус штраф за каждый пустой обязательный атрибут."""
    penalty = MISSING_FIELD_PENALTY * sum(1 for name in REQUIRED_FIELDS if name not in present)
    value = METHOD_CEILING[method] - penalty
    return max(value, Decimal("0")).quantize(Decimal("0.001"))


@dataclass(frozen=True)
class ExtractedProduct:
    """Карточка, как её увидел экстрактор. Ещё не связана ни с товаром, ни с источником."""

    title: str
    product_url: str
    price: Decimal | None
    currency: str | None
    availability: AvailabilityStatus
    method: ExtractionMethod
    price_type: PriceType = PriceType.UNKNOWN
    original_price: Decimal | None = None
    brand: str | None = None
    gtin: str | None = None
    sku: str | None = None
    mpn: str | None = None
    model: str | None = None
    description: str | None = None
    category: str | None = None
    production_time_days: int | None = None
    price_text: str | None = None
    images: list[str] = field(default_factory=list)
    field_sources: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    config_attributes: dict[str, object] = field(default_factory=dict)

    def present_fields(self) -> set[str]:
        """Возвращает поля товара, для которых найдено значение."""
        values: dict[str, object] = {
            "title": self.title or None,
            "description": self.description,
            "brand": self.brand,
            "gtin": self.gtin,
            "sku": self.sku,
            "mpn": self.mpn,
            "model": self.model,
            "category": self.category,
            "images": self.images or None,
            "price": self.price,
            "currency": self.currency,
            "original_price": self.original_price,
            "availability": (
                None if self.availability is AvailabilityStatus.UNKNOWN else self.availability
            ),
            "production_time_days": self.production_time_days,
        }
        return {name for name, value in values.items() if value is not None}

    @property
    def confidence(self) -> Decimal:
        """Оценивает надёжность сведений о товаре."""
        return score_confidence(self.method, self.present_fields())

    def quality_json(self) -> dict[str, object]:
        """Готовит сведения о качестве данных для базы и интерфейса."""
        present = self.present_fields()
        return {
            "method": self.method.value,
            "confidence": float(self.confidence),
            "missing": [name for name in TRACKED_FIELDS if name not in present],
            "field_sources": dict(self.field_sources),
            "notes": list(self.notes),
        }
