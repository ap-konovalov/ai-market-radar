"""Хранит фрагменты текстов и ищет их только в выбранном проекте."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from app.rag.schema import Chunk, SearchFilters

COLLECTION = "radar_chunks"


def _chunk_payload(chunk: Chunk) -> dict:
    """Подготавливает текстовый фрагмент и сведения о нём для поискового хранилища."""
    return {
        "chunk_id": chunk.chunk_id,
        "project_id": chunk.project_id,
        "document_type": chunk.document_type,
        "source_id": chunk.source_id or "",
        "source_title": chunk.source_title,
        "source_url": chunk.source_url,
        "date": chunk.date.isoformat(),
        "category": chunk.category or "",
        "product_id": chunk.product_id or "",
        "listing_id": chunk.listing_id or "",
        "product_type": chunk.product_type or "",
        "text": chunk.text,
        "aspects": list(chunk.aspects),
    }


class QdrantIndex:
    """Хранит тексты для поиска и позволяет выбирать данные нужного проекта."""

    def __init__(
        self,
        *,
        url: str | None = None,
        api_key: str | None = None,
        collection: str = COLLECTION,
        dim: int,
        location: str | None = None,
    ) -> None:
        """Подключается к хранилищу текстов для поиска."""
        self.collection = collection
        self.dim = dim
        self._local = location is not None
        if location is not None:
            
            self.client = QdrantClient(location=location)
        else:
            self.client = QdrantClient(url=url, api_key=api_key)

    def recreate(self) -> None:
        """Удаляет поисковую коллекцию и создаёт её заново."""
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE),
        )
        self._ensure_payload_indexes()

    def _ensure_payload_indexes(self) -> None:
        """Создаёт быстрые фильтры по данным текстовых фрагментов."""
        if self._local:
            return
        for field, schema in (
            ("project_id", PayloadSchemaType.KEYWORD),
            ("source_id", PayloadSchemaType.KEYWORD),
            ("document_type", PayloadSchemaType.KEYWORD),
            ("product_type", PayloadSchemaType.KEYWORD),
            ("aspects", PayloadSchemaType.KEYWORD),
            ("date", PayloadSchemaType.DATETIME),
        ):
            try:
                self.client.create_payload_index(
                    collection_name=self.collection, field_name=field, field_schema=schema
                )
            except Exception:  # noqa: BLE001
                continue

    def ensure(self) -> None:
        """Создаёт поисковую коллекцию, если её ещё нет."""
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE),
            )
        self._ensure_payload_indexes()

    def upsert(self, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]) -> int:
        """Добавляет новые текстовые фрагменты или обновляет сохранённые."""
        points = [
            PointStruct(
                id=chunk_id_to_point(chunk.chunk_id),
                vector=list(vector),
                payload=_chunk_payload(chunk),
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        if not points:
            return 0
        self.client.upsert(collection_name=self.collection, points=points, wait=True)
        return len(points)

    def dense_search(
        self, query_vector: Sequence[float], filters: SearchFilters, limit: int
    ) -> list[tuple[Chunk, float]]:
        """Ищет тексты по смыслу и оставляет только данные выбранного проекта."""
        response = self.client.query_points(
            collection_name=self.collection,
            query=list(query_vector),
            query_filter=filters.qdrant_filter(),
            limit=limit,
            with_payload=True,
        )
        results: list[tuple[Chunk, float]] = []
        for point in response.points:
            payload = point.payload or {}
            chunk = _payload_to_chunk(payload)
            results.append((chunk, float(point.score)))
        return results

    def load_chunks(self, filters: SearchFilters) -> list[Chunk]:
        """Загружает все текстовые фрагменты выбранного проекта."""
        records, _ = self.client.scroll(
            collection_name=self.collection,
            scroll_filter=filters.qdrant_filter(),
            limit=10_000,
            with_payload=True,
            with_vectors=False,
        )
        return [_payload_to_chunk(record.payload or {}) for record in records]

    def count(self, project_id: str | None = None) -> int:
        """Считает число фрагментов, при необходимости — только для одного проекта."""
        flt = None
        if project_id is not None:
            flt = Filter(
                must=[FieldCondition(key="project_id", match=MatchValue(value=project_id))]
            )
        return int(self.client.count(collection_name=self.collection, count_filter=flt).count)


def chunk_id_to_point(chunk_id: str) -> int:
    """Преобразует строковый номер фрагмента в постоянный числовой номер."""
    return uuid.uuid5(uuid.NAMESPACE_URL, chunk_id).int >> 64


def _payload_to_chunk(payload: dict) -> Chunk:
    """Восстанавливает текстовый фрагмент из сохранённых данных."""
    from datetime import date

    return Chunk(
        chunk_id=str(payload["chunk_id"]),
        project_id=str(payload["project_id"]),
        document_type=str(payload["document_type"]),
        source_id=str(payload["source_id"]) or None,
        source_title=str(payload.get("source_title", "")),
        source_url=str(payload["source_url"]),
        date=date.fromisoformat(str(payload["date"])),
        category=str(payload.get("category", "")) or None,
        product_id=str(payload.get("product_id", "")) or None,
        listing_id=str(payload.get("listing_id", "")) or None,
        product_type=str(payload.get("product_type", "")) or None,
        text=str(payload["text"]),
        aspects=list(payload.get("aspects") or []),
    )
