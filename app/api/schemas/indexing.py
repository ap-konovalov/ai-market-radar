"""Описывает запрос на создание поискового индекса проекта."""

import uuid

from pydantic import BaseModel


class IndexRequest(BaseModel):
    """Параметры пересборки индекса."""

    recreate: bool = True


class IndexResponse(BaseModel):
    """Количество фрагментов, добавленных в индекс проекта."""

    project_id: uuid.UUID
    total: int
    reviews: int
    products: int
    by_type: dict[str, int]
    embedder: str
