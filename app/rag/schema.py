"""Описывает текстовые фрагменты, результаты поиска и условия отбора."""

import uuid
from datetime import date
from typing import Self

from pydantic import BaseModel, Field, field_validator

from app.storage.models.enums import ReviewAspect


DOCUMENT_REVIEW = "review"
DOCUMENT_PRODUCT = "product_description"
DOCUMENT_TYPES = frozenset({DOCUMENT_REVIEW, DOCUMENT_PRODUCT})


class Chunk(BaseModel):
    """Хранит часть текста и сведения о ней, нужные для поиска."""

    chunk_id: str
    project_id: str
    document_type: str
    source_id: str | None = None
    source_title: str = ""
    source_url: str
    
    date: date
    category: str | None = None
    product_id: str | None = None
    listing_id: str | None = None
    
    product_type: str | None = None
    
    text: str
    
    aspects: list[str] = Field(default_factory=list)

    @field_validator("document_type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        """Проверяет, что указан поддерживаемый вид текста."""
        if value not in DOCUMENT_TYPES:
            raise ValueError(f"неизвестный document_type: {value}")
        return value


class SearchFilters(BaseModel):
    """Фильтр поиска. `project_id` обязателен — это граница изоляции проектов."""

    project_id: str
    source_ids: list[str] = Field(default_factory=list)
    product_types: list[str] = Field(default_factory=list)
    document_types: list[str] = Field(default_factory=list)
    aspects: list[str] = Field(default_factory=list)
    date_from: date | None = None
    date_to: date | None = None

    @field_validator("project_id")
    @classmethod
    def _project_required(cls, value: str) -> str:
        """Проверяет, что поиск ограничен выбранным проектом."""
        if not value:
            raise ValueError("project_id обязателен: поиск без проекта запрещён")
        return value

    @field_validator("document_types")
    @classmethod
    def _known_document_types(cls, value: list[str]) -> list[str]:
        """Проверяет, что выбраны допустимые виды текстов."""
        for item in value:
            if item not in DOCUMENT_TYPES:
                raise ValueError(f"неизвестный document_type: {item}")
        return value

    @field_validator("aspects")
    @classmethod
    def _known_aspects(cls, value: list[str]) -> list[str]:
        """Проверяет, что выбраны известные темы отзывов."""
        allowed = {aspect.value for aspect in ReviewAspect}
        for item in value:
            if item not in allowed:
                raise ValueError(f"неизвестный аспект: {item}")
        return value

    def qdrant_filter(self):
        """Создаёт условия отбора текстов для поискового хранилища."""
        from qdrant_client.models import (
            DatetimeRange,
            FieldCondition,
            Filter,
            MatchAny,
            MatchValue,
        )

        conditions = [
            FieldCondition(key="project_id", match=MatchValue(value=self.project_id))
        ]
        if self.source_ids:
            conditions.append(
                FieldCondition(key="source_id", match=MatchAny(any=list(self.source_ids)))
            )
        if self.product_types:
            conditions.append(
                FieldCondition(key="product_type", match=MatchAny(any=list(self.product_types)))
            )
        if self.document_types:
            conditions.append(
                FieldCondition(key="document_type", match=MatchAny(any=list(self.document_types)))
            )
        if self.aspects:
            conditions.append(
                FieldCondition(key="aspects", match=MatchAny(any=list(self.aspects)))
            )
        if self.date_from is not None or self.date_to is not None:
            conditions.append(
                FieldCondition(
                    key="date",
                    range=DatetimeRange(
                        gte=self.date_from, lte=self.date_to
                    ),
                )
            )
        return Filter(must=conditions)

    def matches(self, chunk: Chunk) -> bool:
        """Проверяет, подходит ли текст под условия поиска."""
        if chunk.project_id != self.project_id:
            return False
        if self.source_ids and (chunk.source_id or "") not in self.source_ids:
            return False
        if self.product_types and (chunk.product_type or "") not in self.product_types:
            return False
        if self.document_types and chunk.document_type not in self.document_types:
            return False
        if self.aspects and not set(self.aspects) & set(chunk.aspects):
            return False
        if self.date_from is not None and chunk.date < self.date_from:
            return False
        if self.date_to is not None and chunk.date > self.date_to:
            return False
        return True


class RetrievalHit(BaseModel):
    """Найденный фрагмент с оценкой и способом, которым он попал в выдачу."""

    chunk_id: str
    score: float
    document_type: str
    text: str
    source_url: str
    date: date
    source_title: str = ""
    source_id: str | None = None
    product_type: str | None = None
    aspects: list[str] = Field(default_factory=list)
    
    matched_by: str = "hybrid"

    @classmethod
    def from_chunk(cls, chunk: Chunk, *, score: float, matched_by: str) -> Self:
        """Создаёт результат поиска из найденного текстового фрагмента."""
        return cls(
            chunk_id=chunk.chunk_id,
            score=score,
            document_type=chunk.document_type,
            text=chunk.text,
            source_url=chunk.source_url,
            date=chunk.date,
            source_title=chunk.source_title,
            source_id=chunk.source_id,
            product_type=chunk.product_type,
            aspects=list(chunk.aspects),
            matched_by=matched_by,
        )


def project_id_str(value: uuid.UUID | str) -> str:
    """Приводит номер проекта к единому строковому виду."""
    return str(value)
