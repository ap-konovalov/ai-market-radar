"""Описывает товары, их карточки на сайтах и историю цен."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.storage.base import Base, JsonType, enum_type
from app.storage.models.enums import (
    AvailabilityStatus,
    ExtractionMethod,
    MatchRelation,
    MatchStatus,
    MatchType,
    PriceType,
)

if TYPE_CHECKING:
    from app.storage.models.project import Project
    from app.storage.models.reviews import Review
    from app.storage.models.source import Source


class Product(Base):
    """Вариант товара (SKU-уровень). «Чёрный 2 л» и «белый 2 л» — два разных Product."""

    __tablename__ = "products"
    __table_args__ = (Index("ix_products_project_brand_mpn", "project_id", "brand", "mpn"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    brand: Mapped[str | None] = mapped_column(String(120))
    manufacturer_model: Mapped[str | None] = mapped_column(String(120))
    gtin: Mapped[str | None] = mapped_column(String(14))
    mpn: Mapped[str | None] = mapped_column(String(120))
    normalized_name: Mapped[str] = mapped_column(String(300))
    normalized_brand: Mapped[str | None] = mapped_column(String(120))
    product_group_key: Mapped[str | None] = mapped_column(String(200))
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    variant_attributes_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    attributes_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    listings: Mapped[list["ProductListing"]] = relationship(back_populates="product")
    project: Mapped["Project"] = relationship(back_populates="products")
    category: Mapped["Category | None"] = relationship(back_populates="products")


class ProductListing(Base):
    """Карточка на источнике; product_id пуст, пока сопоставление не подтверждено."""

    __tablename__ = "product_listings"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "source_product_id", name="uq_product_listings_source_external"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), index=True
    )
    source_product_id: Mapped[str | None] = mapped_column(String(200))
    title_raw: Mapped[str] = mapped_column(String(500))
    description_raw: Mapped[str | None] = mapped_column(Text)
    brand_raw: Mapped[str | None] = mapped_column(String(120))
    model_raw: Mapped[str | None] = mapped_column(String(120))
    sku: Mapped[str | None] = mapped_column(String(120))
    gtin: Mapped[str | None] = mapped_column(String(14))
    mpn: Mapped[str | None] = mapped_column(String(120))
    category_raw: Mapped[str | None] = mapped_column(String(300))
    attributes_raw_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    product_url: Mapped[str] = mapped_column(String(1000))
    images_json: Mapped[list[str]] = mapped_column(JsonType, default=list)
    extraction_method: Mapped[ExtractionMethod] = mapped_column(enum_type(ExtractionMethod))
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    extraction_fields_json: Mapped[dict] = mapped_column(JsonType, default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    source: Mapped["Source"] = relationship(back_populates="listings")
    product: Mapped["Product | None"] = relationship(back_populates="listings")
    offer_snapshots: Mapped[list["OfferSnapshot"]] = relationship(
        back_populates="product_listing", cascade="all, delete-orphan"
    )
    reviews: Mapped[list["Review"]] = relationship(back_populates="product_listing")


class OfferSnapshot(Base):
    """Наблюдение цены и наличия. Только добавляется; история не перезаписывается."""

    __tablename__ = "offer_snapshots"
    __table_args__ = (
        Index("ix_offer_snapshots_listing_captured", "product_listing_id", "captured_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    product_listing_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("product_listings.id", ondelete="CASCADE"), index=True
    )
    price_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="RUB")
    original_price_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    price_type: Mapped[PriceType] = mapped_column(enum_type(PriceType), default=PriceType.UNKNOWN)
    production_time_days: Mapped[int | None] = mapped_column(Integer)
    availability_status: Mapped[AvailabilityStatus] = mapped_column(
        enum_type(AvailabilityStatus), default=AvailabilityStatus.UNKNOWN
    )
    shipping_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    delivery_estimate: Mapped[str | None] = mapped_column(String(200))
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    source_url: Mapped[str | None] = mapped_column(String(1000))
    raw_price_text: Mapped[str | None] = mapped_column(String(200))

    product_listing: Mapped["ProductListing"] = relationship(back_populates="offer_snapshots")


class Category(Base):
    """Узел таксономии демо-категории. Загружается данными, не зашивается в код."""

    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("project_id", "slug", name="uq_categories_project_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    slug: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    products: Mapped[list["Product"]] = relationship(back_populates="category")
    mappings: Mapped[list["CategoryMapping"]] = relationship(back_populates="category")


class CategoryMapping(Base):
    """Сырая категория сайта → узел таксономии. Один раз на (источник, сырое значение)."""

    __tablename__ = "category_mappings"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "category_raw", name="uq_category_mappings_source_raw"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    category_raw: Mapped[str] = mapped_column(String(300))
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    method: Mapped[str] = mapped_column(String(50), default="rule")
    status: Mapped[str] = mapped_column(String(50), default="suggested")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    category: Mapped["Category | None"] = relationship(back_populates="mappings")


class ProductMatch(Base):
    """Журнал решений о сопоставлении: почему две карточки — один товар."""

    __tablename__ = "product_matches"
    __table_args__ = (
        UniqueConstraint(
            "listing_a_id", "listing_b_id", name="uq_product_matches_pair"
        ),
        Index("ix_product_matches_project_status", "project_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    listing_a_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("product_listings.id", ondelete="CASCADE"), index=True
    )
    listing_b_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("product_listings.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL")
    )
    match_type: Mapped[MatchType] = mapped_column(enum_type(MatchType))
    relation: Mapped[MatchRelation] = mapped_column(enum_type(MatchRelation))
    match_score: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    status: Mapped[MatchStatus] = mapped_column(
        enum_type(MatchStatus), default=MatchStatus.SUGGESTED
    )
    explanation: Mapped[str] = mapped_column(Text, default="")
    fingerprint: Mapped[str] = mapped_column(String(64), default="")
    reviewed_by: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
