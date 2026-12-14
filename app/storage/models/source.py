"""Описывает сайты проекта, задания на сбор и загруженные страницы."""

import uuid
from datetime import datetime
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

from app.storage.base import Base, enum_type
from app.storage.models.enums import (
    AccessMode,
    CrawlJobStatus,
    CrawlJobType,
    RobotsStatus,
    SourceStatus,
    SourceType,
    TermsReviewStatus,
)

if TYPE_CHECKING:
    from app.storage.models.catalog import ProductListing
    from app.storage.models.project import Project
    from app.storage.models.reviews import Review


class Source(Base):
    """Сайт, канал или аккаунт, из которого собираются данные."""

    __tablename__ = "sources"
    __table_args__ = (
        
        UniqueConstraint(
            "project_id", "source_type", "base_url", name="uq_sources_project_type_url"
        ),
        UniqueConstraint(
            "project_id", "source_type", "external_id", name="uq_sources_project_type_external"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    source_type: Mapped[SourceType] = mapped_column(enum_type(SourceType))
    base_url: Mapped[str | None] = mapped_column(String(500))
    
    path_scope: Mapped[str] = mapped_column(String(300), default="")
    
    rate_limit_seconds: Mapped[float | None] = mapped_column(Numeric(6, 2))
    external_id: Mapped[str | None] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(2), default="RU")
    language: Mapped[str] = mapped_column(String(5), default="ru")
    access_mode: Mapped[AccessMode] = mapped_column(
        enum_type(AccessMode), default=AccessMode.PUBLIC
    )
    status: Mapped[SourceStatus] = mapped_column(
        enum_type(SourceStatus), default=SourceStatus.DRAFT
    )
    robots_status: Mapped[RobotsStatus] = mapped_column(
        enum_type(RobotsStatus), default=RobotsStatus.UNKNOWN
    )
    terms_review_status: Mapped[TermsReviewStatus] = mapped_column(
        enum_type(TermsReviewStatus), default=TermsReviewStatus.NOT_REVIEWED
    )
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    project: Mapped["Project"] = relationship(back_populates="sources")
    crawl_jobs: Mapped[list["CrawlJob"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )
    raw_pages: Mapped[list["RawPage"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )
    listings: Mapped[list["ProductListing"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )
    reviews: Mapped[list["Review"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class CrawlJob(Base):
    """Один запуск обхода источника. Статус меняется по жизненному циклу, история сохраняется."""

    __tablename__ = "crawl_jobs"
    __table_args__ = (Index("ix_crawl_jobs_source_status", "source_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    job_type: Mapped[CrawlJobType] = mapped_column(enum_type(CrawlJobType))
    status: Mapped[CrawlJobStatus] = mapped_column(
        enum_type(CrawlJobStatus), default=CrawlJobStatus.PENDING
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pages_discovered: Mapped[int] = mapped_column(Integer, default=0)
    pages_fetched: Mapped[int] = mapped_column(Integer, default=0)
    pages_failed: Mapped[int] = mapped_column(Integer, default=0)
    products_extracted: Mapped[int] = mapped_column(Integer, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text)

    source: Mapped["Source"] = relationship(back_populates="crawl_jobs")


class RawPage(Base):
    """Скачанная страница. Повторный импорт того же URL обновляет запись, а не создаёт новую."""

    __tablename__ = "raw_pages"
    __table_args__ = (
        UniqueConstraint("source_id", "url", name="uq_raw_pages_source_url"),
        Index("ix_raw_pages_content_hash", "content_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str] = mapped_column(String(1000))
    canonical_url: Mapped[str | None] = mapped_column(String(1000))
    content_type: Mapped[str | None] = mapped_column(String(100))
    http_status: Mapped[int | None] = mapped_column(Integer)
    etag: Mapped[str | None] = mapped_column(String(200))
    last_modified: Mapped[str | None] = mapped_column(String(100))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    raw_content_location: Mapped[str | None] = mapped_column(String(500))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    extractor_version: Mapped[str | None] = mapped_column(String(50))

    source: Mapped["Source"] = relationship(back_populates="raw_pages")
