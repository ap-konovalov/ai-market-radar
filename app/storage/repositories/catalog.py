"""Сохраняет карточки товаров и цены, не создавая повторов при новом сборе."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.catalog.normalization import extract_config_keys
from app.core.config import get_settings
from app.crawling.extractors.models import ExtractedProduct
from app.storage.models import (
    Category,
    MatchRelation,
    MatchStatus,
    OfferSnapshot,
    Product,
    ProductListing,
    ProductMatch,
    RawPage,
    Source,
)
from app.storage.models.enums import (
    AvailabilityStatus,
    ExtractionMethod,
    PriceType,
    SourceType,
)


@dataclass(frozen=True)
class CatalogOffer:
    """Последнее известное предложение карточки — вход для расчёта метрик."""

    product_key: str
    source_role: str
    price: Decimal | None
    currency: str
    price_type: PriceType
    captured_at: datetime
    availability: AvailabilityStatus
    production_time_days: int | None
    source_url: str
    snapshot_id: uuid.UUID
    product_confirmed: bool = True
    listing_id: uuid.UUID | None = None
    source_title: str = ""
    title: str = ""
    category_slug: str | None = None
    match_relation: str = "exact"
    config: dict = field(default_factory=dict)


def upsert_raw_page(
    db: Session,
    *,
    source_id: uuid.UUID,
    url: str,
    status_code: int,
    content_type: str | None,
    content_hash: str,
    extractor_version: str | None = None,
) -> tuple[RawPage, bool]:
    """Обновляет запись страницы или создаёт её. Второй элемент — «создана ли сейчас»."""
    page = db.scalar(select(RawPage).where(RawPage.source_id == source_id, RawPage.url == url))
    created = page is None
    if page is None:
        page = RawPage(source_id=source_id, url=url)
        db.add(page)
    page.http_status = status_code
    page.content_type = content_type
    page.content_hash = content_hash
    page.extractor_version = extractor_version
    page.fetched_at = datetime.now(UTC)
    db.commit()
    db.refresh(page)
    return page, created


def get_or_create_product(
    db: Session, *, project_id: uuid.UUID, gtin: str, name: str, brand: str | None
) -> Product:
    """Товар опознаётся по GTIN внутри проекта: один GTIN — один Product."""
    product = db.scalar(
        select(Product).where(Product.project_id == project_id, Product.gtin == gtin)
    )
    if product is not None:
        return product
    product = Product(
        project_id=project_id,
        gtin=gtin,
        brand=brand,
        normalized_name=name.strip().lower(),
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


@dataclass(frozen=True)
class CatalogEntry:
    """Содержит сведения о товаре и цене для страницы каталога."""

    listing_id: uuid.UUID
    source_id: uuid.UUID
    source_title: str
    source_role: str
    title: str
    brand: str | None
    product_url: str
    image: str | None
    method: ExtractionMethod
    confidence: Decimal | None
    missing_fields: tuple[str, ...]
    notes: tuple[str, ...]
    field_sources: dict[str, str]
    price: Decimal | None
    currency: str
    price_type: PriceType
    original_price: Decimal | None
    availability: AvailabilityStatus
    production_time_days: int | None
    captured_at: datetime | None
    product_id: uuid.UUID | None


def _listing_key(product: ExtractedProduct) -> str:
    """Внешний id карточки: явный sku, иначе адрес. Без него повторный скан создаёт дубль."""
    return product.sku or product.product_url


def find_listing(db: Session, *, source_id: uuid.UUID, key: str) -> ProductListing | None:
    """Ищет карточку по внешнему id, а для старых записей — по адресу."""
    return db.scalar(
        select(ProductListing).where(
            ProductListing.source_id == source_id,
            or_(
                ProductListing.source_product_id == key,
                ProductListing.product_url == key,
            ),
        )
    )


def upsert_listing(
    db: Session, *, source_id: uuid.UUID, product: ExtractedProduct
) -> tuple[ProductListing, bool]:
    """Карточка опознаётся по (источник, внешний id): повторный разбор обновляет её.

    Внешний id — sku, а если его нет, канонический адрес. Без такого ключа товар без sku
    получал бы новую запись на каждом скане: NULL в UNIQUE-индексе не конфликтует сам с собой.
    """
    key = _listing_key(product)
    listing = find_listing(db, source_id=source_id, key=key)
    if listing is None and product.sku:
        
        
        by_url = find_listing(db, source_id=source_id, key=product.product_url)
        if by_url is not None and by_url.sku is None:
            listing = by_url
    created = listing is None
    if listing is None:
        listing = ProductListing(
            source_id=source_id,
            source_product_id=key,
            product_url=product.product_url,
            title_raw=product.title,
            extraction_method=product.method,
        )
        db.add(listing)

    listing.source_product_id = key
    listing.title_raw = product.title
    listing.description_raw = product.description
    listing.brand_raw = product.brand
    listing.sku = product.sku
    listing.gtin = product.gtin
    listing.mpn = product.mpn
    listing.model_raw = product.model
    listing.category_raw = product.category
    listing.product_url = product.product_url
    listing.images_json = list(product.images)
    
    config = extract_config_keys(
        title=product.title,
        category=product.category,
        attributes=product.config_attributes,
    ).as_dict()
    listing.attributes_raw_json = {
        **dict(listing.attributes_raw_json or {}),
        "price_text": product.price_text,
        "config": config,
    }
    listing.extraction_method = product.method
    listing.extraction_confidence = product.confidence
    listing.extraction_fields_json = product.quality_json()
    listing.last_seen_at = datetime.now(UTC)
    db.commit()
    db.refresh(listing)
    return listing, created


def link_listing_to_product(db: Session, listing: ProductListing, product_id: uuid.UUID) -> None:
    """Проставляет точное совпадение; отдельный вызов, чтобы факт связи был виден в коде."""
    listing.product_id = product_id
    db.commit()


def add_offer_snapshot(
    db: Session,
    *,
    listing: ProductListing,
    price: Decimal | None,
    currency: str | None,
    availability: AvailabilityStatus,
    production_time_days: int | None,
    source_url: str,
    price_type: PriceType = PriceType.REGULAR,
    original_price: Decimal | None = None,
    raw_price_text: str | None = None,
    observed_at: datetime | None = None,
) -> tuple[OfferSnapshot, bool]:
    """Сохраняет цену, если она изменилась и недавно не записывалась."""
    now = observed_at or datetime.now(UTC)
    previous = db.scalars(
        select(OfferSnapshot)
        .where(OfferSnapshot.product_listing_id == listing.id)
        .order_by(OfferSnapshot.captured_at.desc(), OfferSnapshot.id.desc())
    ).first()
    if previous is not None and (previous.price_amount, previous.availability_status) == (
        price,
        availability,
    ):
        
        window_start = now - timedelta(days=get_settings().price_ttl_days)
        if previous.captured_at.replace(tzinfo=previous.captured_at.tzinfo or UTC) < window_start:
            previous.captured_at = now
            db.commit()
            db.refresh(previous)
        return previous, False

    snapshot = OfferSnapshot(
        product_listing_id=listing.id,
        price_amount=price,
        currency=currency or "RUB",
        price_type=price_type if price is not None else PriceType.UNKNOWN,
        original_price_amount=original_price,
        availability_status=availability,
        production_time_days=production_time_days,
        source_url=source_url,
        raw_price_text=raw_price_text,
        
        
        captured_at=datetime.now(UTC),
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return snapshot, True


def list_catalog(
    db: Session,
    project_id: uuid.UUID,
    *,
    source_id: uuid.UUID | None = None,
    method: ExtractionMethod | None = None,
    limit: int = 200,
) -> list[CatalogEntry]:
    """Карточки проекта с последним снимком цены — то, что показывает страница «Каталог»."""
    listings = db.execute(
        select(ProductListing, Source)
        .join(Source, Source.id == ProductListing.source_id)
        .where(Source.project_id == project_id)
        .order_by(ProductListing.last_seen_at.desc(), ProductListing.id)
    ).all()

    
    selected: list[tuple[ProductListing, Source]] = []
    for listing, source in listings:
        if source_id is not None and listing.source_id != source_id:
            continue
        if method is not None and listing.extraction_method != method:
            continue
        selected.append((listing, source))
        if len(selected) >= limit:
            break

    if not selected:
        return []
    latest = {
        snapshot.product_listing_id: snapshot
        for snapshot in db.scalars(
            select(OfferSnapshot)
            .where(
                OfferSnapshot.product_listing_id.in_([listing.id for listing, _ in selected])
            )
            .order_by(OfferSnapshot.captured_at, OfferSnapshot.id)
        )
    }

    entries: list[CatalogEntry] = []
    for listing, source in selected:
        snapshot = latest.get(listing.id)
        quality = dict(listing.extraction_fields_json or {})
        entries.append(
            CatalogEntry(
                listing_id=listing.id,
                source_id=listing.source_id,
                source_title=source.display_name,
                source_role="own" if source.source_type == SourceType.OWN_STORE else "competitor",
                title=listing.title_raw,
                brand=listing.brand_raw,
                product_url=listing.product_url,
                image=(listing.images_json or [None])[0],
                method=listing.extraction_method,
                confidence=listing.extraction_confidence,
                missing_fields=tuple(quality.get("missing") or ()),
                notes=tuple(quality.get("notes") or ()),
                field_sources=dict(quality.get("field_sources") or {}),
                price=snapshot.price_amount if snapshot else None,
                currency=snapshot.currency if snapshot else "RUB",
                price_type=snapshot.price_type if snapshot else PriceType.UNKNOWN,
                original_price=snapshot.original_price_amount if snapshot else None,
                availability=(
                    snapshot.availability_status if snapshot else AvailabilityStatus.UNKNOWN
                ),
                production_time_days=snapshot.production_time_days if snapshot else None,
                captured_at=snapshot.captured_at if snapshot else None,
                product_id=listing.product_id,
            )
        )
    return entries


def _confirmed_product_ids(db: Session, project_id: uuid.UUID) -> set[uuid.UUID]:
    """Товары, чьё сопоставление участвует в Price Index."""
    confirmed: set[uuid.UUID] = set()
    for product in db.scalars(select(Product).where(Product.project_id == project_id)):
        if product.gtin:
            confirmed.add(product.id)
    matches = db.scalars(
        select(ProductMatch).where(
            ProductMatch.project_id == project_id,
            ProductMatch.status == MatchStatus.CONFIRMED,
            ProductMatch.relation.in_([MatchRelation.EXACT, MatchRelation.COMPARABLE]),
        )
    )
    for match in matches:
        if match.product_id is not None:
            confirmed.add(match.product_id)
    return confirmed


def latest_offers(db: Session, project_id: uuid.UUID) -> list[CatalogOffer]:
    """Последнее предложение по каждой карточке проекта — вход для Price Index."""
    rows = db.execute(
        select(OfferSnapshot, ProductListing, Source, Product)
        .join(ProductListing, ProductListing.id == OfferSnapshot.product_listing_id)
        .join(Source, Source.id == ProductListing.source_id)
        .outerjoin(Product, Product.id == ProductListing.product_id)
        .where(Source.project_id == project_id)
        .order_by(OfferSnapshot.captured_at.desc(), OfferSnapshot.id.desc())
    ).all()

    confirmed_products = _confirmed_product_ids(db, project_id)
    category_slugs = _category_slugs(db, project_id)
    relations = _product_relations(db, project_id)
    offers: list[CatalogOffer] = []
    seen: set[uuid.UUID] = set()
    for snapshot, listing, source, product in rows:
        if snapshot.product_listing_id in seen:
            continue
        seen.add(snapshot.product_listing_id)
        
        product_key = f"product:{product.id}" if product else f"listing:{listing.id}"
        config = dict((listing.attributes_raw_json or {}).get("config") or {})
        category_slug = (
            category_slugs.get(product.category_id) if product is not None else None
        ) or _config_category(config)
        offers.append(
            CatalogOffer(
                product_key=product_key,
                source_role="own" if source.source_type == SourceType.OWN_STORE else "competitor",
                price=snapshot.price_amount,
                currency=snapshot.currency,
                price_type=snapshot.price_type,
                captured_at=snapshot.captured_at,
                availability=snapshot.availability_status,
                production_time_days=snapshot.production_time_days,
                source_url=snapshot.source_url or listing.product_url,
                snapshot_id=snapshot.id,
                product_confirmed=product is not None and product.id in confirmed_products,
                listing_id=listing.id,
                source_title=source.display_name,
                title=listing.title_raw,
                category_slug=category_slug,
                match_relation=(
                    relations.get(product.id, "exact") if product is not None else "exact"
                ),
                config=config,
            )
        )
    return offers


def _product_relations(db: Session, project_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """product_id → relation: exact понимается по GTIN, всё остальное подтверждено человеком."""
    relations: dict[uuid.UUID, str] = {}
    matches = db.scalars(
        select(ProductMatch).where(
            ProductMatch.project_id == project_id,
            ProductMatch.status == MatchStatus.CONFIRMED,
            ProductMatch.product_id.is_not(None),
        )
    )
    for match in matches:
        relations[match.product_id] = match.relation.value
    return relations


def _category_slugs(db: Session, project_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """id подкатегории → slug: ассортиментный обзор группирует товары по подкатегориям."""
    return {
        category.id: category.slug
        for category in db.scalars(select(Category).where(Category.project_id == project_id))
    }


def _config_category(config: dict) -> str | None:
    """Подкатегория по типу изделия, если Product ещё не получил category_id.

    Категорию ставит матчинг при прогоне; до него тип изделия уже известен из разметки,
    и ассортиментный разрыв без него показывает «без подкатегории» вместо реальной группы.
    """
    product_type = config.get("product_type")
    if not isinstance(product_type, str) or not product_type:
        return None
    from app.catalog.taxonomy import TYPE_TO_SLUG

    return TYPE_TO_SLUG.get(product_type)


def offer_history(
    db: Session,
    project_id: uuid.UUID,
    *,
    listing_id: uuid.UUID | None = None,
    limit: int = 500,
) -> dict[uuid.UUID, list[tuple[datetime, Decimal | None, str]]]:
    """История цен по карточкам: (captured_at, price, price_type) по возрастанию времени."""
    query = (
        select(OfferSnapshot, ProductListing)
        .join(ProductListing, ProductListing.id == OfferSnapshot.product_listing_id)
        .join(Source, Source.id == ProductListing.source_id)
        .where(Source.project_id == project_id)
        .order_by(OfferSnapshot.captured_at, OfferSnapshot.id)
    )
    if listing_id is not None:
        query = query.where(OfferSnapshot.product_listing_id == listing_id)
    history: dict[uuid.UUID, list[tuple[datetime, Decimal | None, str]]] = {}
    for snapshot, listing in db.execute(query.limit(limit)).all():
        history.setdefault(listing.id, []).append(
            (snapshot.captured_at, snapshot.price_amount, snapshot.price_type.value)
        )
    return history
