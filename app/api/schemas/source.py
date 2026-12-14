"""Описывает сайты и другие источники данных проекта."""

import uuid
from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.storage.models.enums import (
    AccessMode,
    RobotsStatus,
    SourceStatus,
    SourceType,
    TermsReviewStatus,
)


class SourceCreate(BaseModel):
    """Сведения, которые пользователь указывает при подключении нового сайта."""

    display_name: str = Field(min_length=1, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    external_id: str | None = Field(default=None, max_length=200)
    
    path_scope: str = Field(default="", max_length=300)
    rate_limit_seconds: float | None = Field(default=None, ge=0, le=60)
    country: str = Field(default="RU", min_length=2, max_length=2)
    language: str = Field(default="ru", min_length=2, max_length=5)
    access_mode: AccessMode = AccessMode.PUBLIC
    status: SourceStatus = SourceStatus.DRAFT
    robots_status: RobotsStatus = RobotsStatus.UNKNOWN
    terms_review_status: TermsReviewStatus = TermsReviewStatus.NOT_REVIEWED

    @field_validator("path_scope")
    @classmethod
    def _normalize_scope(cls, value: str) -> str:
        """Приводит путь к единому виду: добавляет начальный слэш и убирает конечный."""
        scope = value.strip()
        if not scope or scope == "/":
            return ""
        if not scope.startswith("/"):
            scope = f"/{scope}"
        return scope.rstrip("/")

    @model_validator(mode="after")
    def _require_locator(self) -> Self:
        """Проверяет, что у источника указан адрес сайта или внешний идентификатор."""
        if not self.base_url and not self.external_id:
            raise ValueError("нужен base_url или external_id")
        return self


class SourceUpdate(BaseModel):
    """Изменения настроек сайта. Его основной адрес после создания не меняется."""

    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    path_scope: str | None = Field(default=None, max_length=300)
    rate_limit_seconds: float | None = Field(default=None, ge=0, le=60)
    access_mode: AccessMode | None = None
    status: SourceStatus | None = None
    robots_status: RobotsStatus | None = None
    terms_review_status: TermsReviewStatus | None = None

    @field_validator("path_scope")
    @classmethod
    def _normalize_scope(cls, value: str | None) -> str | None:
        """Приводит путь к тому же виду, что и при создании источника."""
        if value is None:
            return None
        scope = value.strip()
        if not scope or scope == "/":
            return ""
        if not scope.startswith("/"):
            scope = f"/{scope}"
        return scope.rstrip("/")


class SourceRead(BaseModel):
    """Сведения об источнике данных, которые приложение возвращает пользователю."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    source_type: SourceType
    base_url: str | None
    path_scope: str
    rate_limit_seconds: float | None
    external_id: str | None
    display_name: str
    country: str
    language: str
    access_mode: AccessMode
    status: SourceStatus
    robots_status: RobotsStatus
    terms_review_status: TermsReviewStatus
    last_successful_sync_at: datetime | None
    created_at: datetime
