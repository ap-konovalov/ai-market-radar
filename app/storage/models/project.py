"""Описывает проект и сведения о магазине."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.storage.base import Base, JsonType

if TYPE_CHECKING:
    from app.storage.models.catalog import Product
    from app.storage.models.reviews import Review
    from app.storage.models.source import Source


class Project(Base):
    """Один аккаунт: свой магазин, его конкуренты и всё, что по ним собрано."""

    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    plan: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    business_profile: Mapped["BusinessProfile | None"] = relationship(
        back_populates="project", cascade="all, delete-orphan", uselist=False
    )
    sources: Mapped[list["Source"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    products: Mapped[list["Product"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    reviews: Mapped[list["Review"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class BusinessProfile(Base):
    """Анкета магазина: как называется, где торгует, в какой валюте, чего хочет."""

    __tablename__ = "business_profiles"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), unique=True
    )
    business_name: Mapped[str] = mapped_column(String(200))
    store_url: Mapped[str | None] = mapped_column(String(500))
    country: Mapped[str] = mapped_column(String(2), default="RU")
    language: Mapped[str] = mapped_column(String(5), default="ru")
    currency: Mapped[str] = mapped_column(String(3), default="RUB")
    business_description: Mapped[str | None] = mapped_column(Text)
    target_audience: Mapped[str | None] = mapped_column(Text)
    categories_of_interest: Mapped[list[str]] = mapped_column(JsonType, default=list)
    business_goals: Mapped[list[str]] = mapped_column(JsonType, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    project: Mapped["Project"] = relationship(back_populates="business_profile")
