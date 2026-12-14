"""Делит отзывы и описания товаров на небольшие части для поиска."""

from __future__ import annotations

import re
import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.rag.schema import (
    DOCUMENT_PRODUCT,
    DOCUMENT_REVIEW,
    Chunk,
)
from app.reviews.aspects import ASPECT_KEYWORDS
from app.reviews.sanitize import injection_flags
from app.storage.models import ProductListing, Review, ReviewInsight, Source

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_WHITESPACE = re.compile(r"\s+")


def _sentences(text: str) -> list[str]:
    """Предложения текста, обрезанные по краям; пустые отбрасываются."""
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def _normalize_for_dedup(text: str) -> str:
    return _WHITESPACE.sub(" ", text.strip().lower())


def template_sentences(
    sentences_by_doc: Sequence[Sequence[str]], *, df_threshold: float = 0.12
) -> frozenset[str]:
    """Предложения-шаблоны: встречаются в доле документов не ниже порога.

    Шаблонный текст страниц (шапки, повторяющиеся фразы корпуса) не несёт смысла и мешает
    лексическому поиску. Порог задан долей документов, а не абсолютным числом: одно и то же
    правило работает и на 360 отзывах, и на большем корпусе.
    """
    total = len(sentences_by_doc)
    if total == 0:
        return frozenset()
    document_frequency: Counter[str] = Counter()
    for sentences in sentences_by_doc:
        seen = {_normalize_for_dedup(sentence) for sentence in sentences if sentence}
        document_frequency.update(seen)
    limit = max(2, int(total * df_threshold))
    return frozenset(sentence for sentence, count in document_frequency.items() if count >= limit)


def strip_templates(text: str, templates: frozenset[str]) -> str:
    """Убирает шаблонные предложения; если не осталось ничего — возвращает исходный текст."""
    if not templates:
        return text
    kept = [
        sentence
        for sentence in _sentences(text)
        if _normalize_for_dedup(sentence) not in templates
    ]
    stripped = " ".join(kept).strip()
    return stripped or text


def _aspect_keywords_present(text: str) -> list[str]:
    """Аспекты, чьи ключевые слова есть в тексте: по ним фильтруется поиск."""
    lowered = text.lower()
    return [
        aspect.value
        for aspect, keywords in ASPECT_KEYWORDS.items()
        if any(keyword in lowered for keyword in keywords)
    ]


@dataclass
class _ReviewRow:
    review_id: uuid.UUID
    project_id: uuid.UUID
    source_id: uuid.UUID
    source: Source
    listing: ProductListing | None
    external_review_id: str
    text: str
    review_date: object
    source_url: str
    aspects: list[str]


def _site_slug(source: Source) -> str:
    """Стабильный слаг сайта из base_url: own-store, competitor-a. Не зависит от UUID в базе."""
    if source.base_url:
        return source.base_url.rstrip("/").rsplit("/", 1)[-1]
    return str(source.id)


def _listing_key(listing: ProductListing) -> str:
    """Стабильный ключ карточки: sku/внешний id, а без них — слаг из адреса."""
    if listing.source_product_id:
        return listing.source_product_id
    if listing.sku:
        return listing.sku
    return listing.product_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".html")


def _review_rows(db: Session, project_id: uuid.UUID) -> list[_ReviewRow]:
    """Отзывы проекта с источником, карточкой и аспектами (аспекты — из кэша разметки)."""
    rows = db.execute(
        select(Review, Source, ProductListing)
        .join(Source, Source.id == Review.source_id)
        .outerjoin(ProductListing, ProductListing.id == Review.product_listing_id)
        .where(Review.project_id == project_id)
    ).all()
    aspect_map: dict[uuid.UUID, set[str]] = {}
    for review_id, aspect in db.execute(
        select(ReviewInsight.review_id, ReviewInsight.aspect).where(
            ReviewInsight.project_id == project_id
        )
    ).all():
        aspect_map.setdefault(review_id, set()).add(aspect.value)
    result: list[_ReviewRow] = []
    for review, source, listing in rows:
        result.append(
            _ReviewRow(
                review_id=review.id,
                project_id=review.project_id,
                source_id=review.source_id,
                source=source,
                listing=listing,
                external_review_id=review.external_review_id,
                text=review.text_masked,
                review_date=review.review_date,
                source_url=review.source_url,
                aspects=sorted(aspect_map.get(review.id, set())),
            )
        )
    return result


def _product_type(listing: ProductListing) -> str | None:
    config = (listing.attributes_raw_json or {}).get("config") or {}
    value = config.get("product_type")
    return str(value) if value else None


def _product_document(listing: ProductListing, source: Source) -> str:
    """Текст описания товара: название, категория, атрибуты и цена — для смыслового поиска."""
    attributes = listing.attributes_raw_json or {}
    config = attributes.get("config") or {}
    parts = [listing.title_raw]
    if listing.brand_raw:
        parts.append(f"Бренд: {listing.brand_raw}.")
    if config:
        readable = ", ".join(f"{key}={value}" for key, value in config.items())
        parts.append(f"Конфигурация: {readable}.")
    if listing.category_raw:
        parts.append(f"Категория: {listing.category_raw}.")
    description = (listing.description_raw or "").strip()
    if description:
        parts.append(description)
    return " ".join(part for part in parts if part).strip()


def build_corpus(
    db: Session,
    project_id: uuid.UUID,
    *,
    df_threshold: float = 0.12,
    max_chars: int = 800,
) -> list[Chunk]:
    """Собирает корпус фрагментов проекта: отзывы и описания товаров.

    Шаблонные предложения считаются по отзывам проекта; очищенный текст не короче минимума,
    иначе отзыв из сплошных шаблонов индексировался бы пустым. Одинаковый текст в рамках
    одного документа индексируется один раз.
    """
    reviews = _review_rows(db, project_id)
    templates = template_sentences(
        [_sentences(row.text) for row in reviews], df_threshold=df_threshold
    )

    chunks: list[Chunk] = []
    seen: set[tuple[str, str, str]] = set()

    for row in reviews:
        
        if injection_flags(row.text):
            continue
        text = strip_templates(row.text, templates)
        key = (DOCUMENT_REVIEW, str(row.review_id), _normalize_for_dedup(text))
        if key in seen:
            continue
        seen.add(key)
        listing = row.listing
        product_type = _product_type(listing) if listing is not None else None
        aspects = row.aspects or _aspect_keywords_present(text)
        chunks.append(
            Chunk(
                chunk_id=f"review:{_site_slug(row.source)}:{row.external_review_id}",
                project_id=str(row.project_id),
                document_type=DOCUMENT_REVIEW,
                source_id=str(row.source_id),
                source_title=row.source.display_name,
                source_url=row.source_url,
                date=row.review_date,  # type: ignore[arg-type]
                product_id=str(listing.product_id) if listing and listing.product_id else None,
                listing_id=str(listing.id) if listing else None,
                product_type=product_type,
                text=text,
                aspects=aspects,
            )
        )

    listings = db.execute(
        select(ProductListing, Source)
        .join(Source, Source.id == ProductListing.source_id)
        .where(Source.project_id == project_id)
    ).all()
    for listing, source in listings:
        document = _product_document(listing, source)
        if not document:
            continue
        for index, piece in _windows(document, max_chars=max_chars):
            key = (DOCUMENT_PRODUCT, str(listing.id), _normalize_for_dedup(piece))
            if key in seen:
                continue
            seen.add(key)
            chunks.append(
                Chunk(
                    chunk_id=f"product:{_site_slug(source)}:{_listing_key(listing)}:{index}",
                    project_id=str(project_id),
                    document_type=DOCUMENT_PRODUCT,
                    source_id=str(source.id),
                    source_title=source.display_name,
                    source_url=listing.product_url,
                    date=(
                        listing.last_seen_at.date()
                        if listing.last_seen_at
                        else listing.created_at.date()
                    ),
                    product_id=str(listing.product_id) if listing.product_id else None,
                    listing_id=str(listing.id),
                    product_type=_product_type(listing),
                    text=piece,
                )
            )

    return chunks


def _windows(text: str, *, max_chars: int) -> Iterable[tuple[int, str]]:
    """Режет длинный текст на окна по предложениям, не разрывая предложение посередине."""
    sentences = _sentences(text)
    index = 0
    buffer: list[str] = []
    length = 0
    for sentence in sentences:
        if buffer and length + len(sentence) + 1 > max_chars:
            yield index, " ".join(buffer).strip()
            index += 1
            buffer = []
            length = 0
        buffer.append(sentence)
        length += len(sentence) + 1
    if buffer:
        yield index, " ".join(buffer).strip()
