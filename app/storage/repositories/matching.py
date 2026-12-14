"""Находит пары товаров и сохраняет решения о совпадении."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.storage.models import (
    Category,
    OfferSnapshot,
    Product,
    ProductListing,
    ProductMatch,
    Source,
)
from app.storage.models.enums import MatchRelation, MatchStatus, MatchType


@dataclass(frozen=True)
class ListingComparison:
    """Поля карточки и последняя цена для наглядного сравнения пары."""

    brand: str | None
    model: str | None
    sku: str | None
    gtin: str | None
    category: str | None
    config: dict[str, object]
    price: float | None
    currency: str | None
    price_type: str | None
    production_time_days: int | None


@dataclass(frozen=True)
class MatchEntry:
    """Пара карточек для очереди подтверждения: кто с кем, почему и с каким статусом."""

    match_id: uuid.UUID
    relation: MatchRelation
    match_type: MatchType
    status: MatchStatus
    score: float
    explanation: str
    product_id: uuid.UUID | None
    listing_a_id: uuid.UUID
    listing_a_title: str
    listing_a_source: str
    listing_a_role: str
    listing_a_comparison: ListingComparison
    listing_b_id: uuid.UUID
    listing_b_title: str
    listing_b_source: str
    listing_b_role: str
    listing_b_comparison: ListingComparison
    reviewed_by: str | None
    reviewed_at: datetime | None


def _role(source: Source) -> str:
    return "own" if source.source_type.value == "own_store" else "competitor"


def _comparison(db: Session, listing: ProductListing) -> ListingComparison:
    """Готовит понятные для клиента характеристики и последний снимок цены."""
    raw_attributes = listing.attributes_raw_json or {}
    config = raw_attributes.get("config") or {}
    snapshot = db.scalar(
        select(OfferSnapshot)
        .where(OfferSnapshot.product_listing_id == listing.id)
        .order_by(OfferSnapshot.captured_at.desc())
        .limit(1)
    )
    return ListingComparison(
        brand=listing.brand_raw,
        model=listing.model_raw,
        sku=listing.sku,
        gtin=listing.gtin,
        category=listing.category_raw,
        config={
            key: config[key]
            for key in (
                "product_type",
                "format",
                "cover_material",
                "volume_pages",
                "personalization",
            )
            if config.get(key) is not None
        },
        price=float(snapshot.price_amount) if snapshot and snapshot.price_amount is not None else None,
        currency=snapshot.currency if snapshot else None,
        price_type=snapshot.price_type.value if snapshot else None,
        production_time_days=snapshot.production_time_days if snapshot else None,
    )


def list_matches(
    db: Session,
    project_id: uuid.UUID,
    *,
    relation: MatchRelation | None = None,
    status: MatchStatus | None = None,
    limit: int = 200,
) -> list[MatchEntry]:
    """Пары проекта, свежие сверху. Фильтры — по отношению и статусу."""
    query = (
        select(ProductMatch)
        .where(ProductMatch.project_id == project_id)
        .order_by(ProductMatch.created_at.desc(), ProductMatch.id)
    )
    if relation is not None:
        query = query.where(ProductMatch.relation == relation)
    if status is not None:
        query = query.where(ProductMatch.status == status)
    matches = list(db.scalars(query.limit(limit)))

    entries: list[MatchEntry] = []
    for match in matches:
        info = pair_info(db, match)
        if info is None:
            continue
        entries.append(info)
    return entries


def pair_info(db: Session, match: ProductMatch) -> MatchEntry | None:
    """Подтягивает названия и источники обеих карточек пары."""
    a = db.execute(
        select(ProductListing, Source)
        .join(Source, Source.id == ProductListing.source_id)
        .where(ProductListing.id == match.listing_a_id)
    ).first()
    b = db.execute(
        select(ProductListing, Source)
        .join(Source, Source.id == ProductListing.source_id)
        .where(ProductListing.id == match.listing_b_id)
    ).first()
    if a is None or b is None:
        return None
    (listing_a, source_a), (listing_b, source_b) = a, b
    return MatchEntry(
        match_id=match.id,
        relation=match.relation,
        match_type=match.match_type,
        status=match.status,
        score=float(match.match_score),
        explanation=match.explanation,
        product_id=match.product_id,
        listing_a_id=listing_a.id,
        listing_a_title=listing_a.title_raw,
        listing_a_source=source_a.display_name,
        listing_a_role=_role(source_a),
        listing_a_comparison=_comparison(db, listing_a),
        listing_b_id=listing_b.id,
        listing_b_title=listing_b.title_raw,
        listing_b_source=source_b.display_name,
        listing_b_role=_role(source_b),
        listing_b_comparison=_comparison(db, listing_b),
        reviewed_by=match.reviewed_by,
        reviewed_at=match.reviewed_at,
    )


def get_match(db: Session, project_id: uuid.UUID, match_id: uuid.UUID) -> ProductMatch | None:
    """Пара внутри проекта; чужой id → None."""
    return db.scalar(
        select(ProductMatch).where(
            ProductMatch.id == match_id, ProductMatch.project_id == project_id
        )
    )


def _product_for_pair(db: Session, match: ProductMatch) -> Product | None:
    """Канонический товар пары: существующий или новый для подтверждённой связи."""
    if match.product_id is not None:
        return db.get(Product, match.product_id)
    listing = db.get(ProductListing, match.listing_a_id)
    if listing is None:
        return None
    product = Product(
        project_id=match.project_id,
        normalized_name=listing.title_raw.strip().lower(),
        brand=listing.brand_raw,
        product_group_key=f"match:{match.id}",
        attributes_json=dict((listing.attributes_raw_json or {}).get("config") or {}),
    )
    db.add(product)
    db.flush()
    return product


def _link(db: Session, listing_ids: list[uuid.UUID], product_id: uuid.UUID) -> None:
    for listing in db.scalars(select(ProductListing).where(ProductListing.id.in_(listing_ids))):
        listing.product_id = product_id


def decide_match(
    db: Session,
    match: ProductMatch,
    *,
    status: MatchStatus,
    reviewed_by: str | None = None,
) -> ProductMatch:
    """Фиксирует решение человека. Подтверждение привязывает карточки к общему товару."""
    match.status = status
    match.reviewed_by = reviewed_by
    match.reviewed_at = datetime.now(UTC)
    if status is MatchStatus.CONFIRMED:
        product = _product_for_pair(db, match)
        if product is not None:
            match.product_id = product.id
            _link(db, [match.listing_a_id, match.listing_b_id], product.id)
    elif status is MatchStatus.REJECTED:
        
        match.product_id = None
        for listing in db.scalars(
            select(ProductListing).where(
                ProductListing.id.in_([match.listing_a_id, match.listing_b_id])
            )
        ):
            listing.product_id = None
    db.commit()
    db.refresh(match)
    return match


def seed_categories(db: Session, project_id: uuid.UUID, taxonomy: list[dict[str, str]]) -> int:
    """Загружает таксономию подкатегорий проекта (идемпотентно по slug)."""
    existing = {
        category.slug
        for category in db.scalars(select(Category).where(Category.project_id == project_id))
    }
    created = 0
    for node in taxonomy:
        if node["slug"] in existing:
            continue
        db.add(
            Category(
                project_id=project_id,
                slug=node["slug"],
                name=node["name"],
            )
        )
        created += 1
    db.commit()
    return created


def list_categories(db: Session, project_id: uuid.UUID) -> list[Category]:
    """Таксономия проекта в порядке создания."""
    return list(
        db.scalars(
            select(Category)
            .where(Category.project_id == project_id)
            .order_by(Category.created_at, Category.slug)
        )
    )
