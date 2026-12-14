"""Описывает проект и сведения о магазине."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    """Данные, которые пользователь указывает при создании проекта."""

    name: str = Field(min_length=1, max_length=200)
    plan: str | None = Field(default=None, max_length=50)


class ProjectUpdate(BaseModel):
    """Изменения, которые пользователь вносит в проект."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    plan: str | None = Field(default=None, max_length=50)


class ProjectRead(BaseModel):
    """Сведения о проекте, которые приложение возвращает пользователю."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    plan: str | None
    created_at: datetime


class BusinessProfileIn(BaseModel):
    """Анкета магазина; используется и при создании, и при замене."""

    business_name: str = Field(min_length=1, max_length=200)
    store_url: str | None = Field(default=None, max_length=500)
    country: str = Field(default="RU", min_length=2, max_length=2)
    language: str = Field(default="ru", min_length=2, max_length=5)
    currency: str = Field(default="RUB", min_length=3, max_length=3)
    business_description: str | None = None
    target_audience: str | None = None
    categories_of_interest: list[str] = Field(default_factory=list)
    business_goals: list[str] = Field(default_factory=list)


class BusinessProfileRead(BusinessProfileIn):
    """Сведения о магазине, которые приложение возвращает пользователю."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    created_at: datetime
