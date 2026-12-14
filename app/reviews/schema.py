"""Описывает отзыв и темы, найденные в его тексте."""

import uuid
from datetime import date

from pydantic import BaseModel, Field, field_validator

from app.storage.models.enums import ReviewAspect, ReviewSentiment

ASPECT_LABELS = {
    ReviewAspect.LEATHER_QUALITY: "качество кожи",
    ReviewAspect.EMBOSSING_QUALITY: "качество тиснения",
    ReviewAspect.PRODUCTION_TIME: "срок изготовления",
    ReviewAspect.MATCHES_LAYOUT: "соответствие макету",
    ReviewAspect.PACKAGING: "упаковка",
    ReviewAspect.COMMUNICATION: "общение",
    ReviewAspect.DELIVERY: "доставка",
    ReviewAspect.PRICE: "цена",
}


class AspectMention(BaseModel):
    """Одно упоминание аспекта в отзыве с фразой-основанием."""

    aspect: ReviewAspect
    sentiment: ReviewSentiment
    quote: str = Field(default="", max_length=500)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("quote")
    @classmethod
    def _strip_quote(cls, value: str) -> str:
        """Убирает лишние пробелы и кавычки вокруг цитаты."""
        return " ".join(value.split())


class ReviewAspectExtraction(BaseModel):
    """Результат разметки одного отзыва: список аспектов без повторов."""

    review_id: str
    aspects: list[AspectMention] = Field(default_factory=list)

    @field_validator("aspects")
    @classmethod
    def _unique_aspects(cls, value: list[AspectMention]) -> list[AspectMention]:
        """Убирает повторяющиеся темы в одном отзыве."""
        seen: set[ReviewAspect] = set()
        result: list[AspectMention] = []
        for item in value:
            if item.aspect in seen:
                continue
            seen.add(item.aspect)
            result.append(item)
        return result


class ReviewRecord(BaseModel):
    """Отзыв, готовый к записи: обезличенный текст и его разметка."""

    external_review_id: str
    rating: int | None = Field(default=None, ge=1, le=5)
    text: str = Field(min_length=20, max_length=4000)
    review_date: date
    source_url: str | None = None
    product_listing_id: uuid.UUID | None = None
    pii_removed: list[str] = Field(default_factory=list)
    untrusted_flags: list[str] = Field(default_factory=list)
    aspects: list[AspectMention] = Field(default_factory=list)
