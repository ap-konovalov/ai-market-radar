"""Описывает отзывы покупателей и найденные в них темы."""

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.storage.base import Base, JsonType, enum_type
from app.storage.models.enums import (
    AccessMode,
    ExtractionSource,
    InsightType,
    ReviewAspect,
    ReviewSentiment,
)

if TYPE_CHECKING:
    from app.storage.models.catalog import ProductListing
    from app.storage.models.project import Project
    from app.storage.models.source import Source


class Review(Base):
    """Публичный отзыв о карточке товара в том виде, в каком его можно перепроверить."""

    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "external_review_id", name="uq_reviews_source_external"
        ),
        Index("ix_reviews_project_captured", "project_id", "captured_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    product_listing_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("product_listings.id", ondelete="SET NULL"), index=True
    )
    external_review_id: Mapped[str] = mapped_column(String(120))
    rating: Mapped[int | None] = mapped_column(Integer)
    
    text_masked: Mapped[str] = mapped_column(Text)
    review_date: Mapped[date] = mapped_column(Date)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_url: Mapped[str] = mapped_column(String(1000))
    access_mode: Mapped[AccessMode] = mapped_column(
        enum_type(AccessMode), default=AccessMode.MANUAL_FIXTURE
    )
    
    retention_policy: Mapped[str] = mapped_column(String(200), default="")
    retention_until: Mapped[date | None] = mapped_column(Date)
    pii_removed_json: Mapped[list[str]] = mapped_column(JsonType, default=list)
    
    
    untrusted_flags_json: Mapped[list[str]] = mapped_column(JsonType, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    source: Mapped["Source"] = relationship(back_populates="reviews")
    product_listing: Mapped["ProductListing | None"] = relationship(back_populates="reviews")
    project: Mapped["Project"] = relationship(back_populates="reviews")
    insights: Mapped[list["ReviewInsight"]] = relationship(
        back_populates="review", cascade="all, delete-orphan"
    )


class ReviewInsight(Base):
    """Аспект отзыва: о чём сказано, как и насколько уверенно."""

    __tablename__ = "review_insights"
    __table_args__ = (Index("ix_review_insights_project_aspect", "project_id", "aspect"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    review_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), index=True
    )
    aspect: Mapped[ReviewAspect] = mapped_column(enum_type(ReviewAspect))
    sentiment: Mapped[ReviewSentiment] = mapped_column(enum_type(ReviewSentiment))
    insight_type: Mapped[InsightType] = mapped_column(enum_type(InsightType))
    confidence: Mapped[float] = mapped_column(default=1.0)
    
    evidence_quote: Mapped[str] = mapped_column(String(500), default="")
    extraction_source: Mapped[ExtractionSource] = mapped_column(
        enum_type(ExtractionSource), default=ExtractionSource.RULE
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    review: Mapped["Review"] = relationship(back_populates="insights")
