"""Ищет подходящие фрагменты текста и при необходимости меняет их порядок."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.rag.bm25 import Bm25Index
from app.rag.embedder import Embedder
from app.rag.fusion import fuse_chunks
from app.rag.index import QdrantIndex
from app.rag.schema import Chunk, RetrievalHit, SearchFilters


@dataclass
class RetrievalConfig:
    """Параметры одного поиска: сколько брать из каждого источника и как сливать."""

    dense_k: int = 50
    lexical_k: int = 50
    rrf_k: int = 60
    limit: int = 10
    enable_rerank: bool = False
    rerank_candidates: int = 20


class Retriever:
    """Ищет в проекте подходящие тексты по словам и смыслу."""

    def __init__(
        self,
        index: QdrantIndex,
        embedder: Embedder,
        *,
        reranker=None,
        config: RetrievalConfig | None = None,
    ) -> None:
        """Подготавливает поиск по текстам проекта."""
        self.index = index
        self.embedder = embedder
        self.reranker = reranker
        self.config = config or RetrievalConfig()

    def search(
        self,
        query: str,
        filters: SearchFilters,
        *,
        limit: int | None = None,
    ) -> list[RetrievalHit]:
        """Ищет тексты по словам и смыслу, затем объединяет результаты."""
        limit = limit or self.config.limit
        query_vector = self.embedder.embed_query(query)
        dense = self.index.dense_search(query_vector, filters, self.config.dense_k)

        corpus: Sequence[Chunk] = self.index.load_chunks(filters)
        lexical_hits: list[tuple[Chunk, float]] = []
        if corpus:
            lexical_hits = Bm25Index(corpus).search(query, filters, self.config.lexical_k)

        fused = fuse_chunks(
            dense,
            lexical_hits,
            k=self.config.rrf_k,
            limit=max(
                limit,
                self.config.rerank_candidates if self.config.enable_rerank else limit,
            ),
        )

        hits = [
            RetrievalHit.from_chunk(chunk, score=score, matched_by="hybrid")
            for chunk, score in fused
        ]

        if self.config.enable_rerank and self.reranker is not None and hits:
            hits = self._rerank(query, hits, limit)

        hits = hits[:limit]
        
        return [hit for hit in hits if hit.source_url and hit.date]

    def _rerank(self, query: str, hits: list[RetrievalHit], limit: int) -> list[RetrievalHit]:
        """Меняет порядок найденных текстов по их близости к запросу."""
        candidates = hits[: self.config.rerank_candidates]
        order = self.reranker.rerank(query, [hit.text for hit in candidates])
        reranked = [
            candidates[position].model_copy(
                update={"score": float(score), "matched_by": "rerank"}
            )
            for position, score in order
        ]
        return reranked[:limit]


class CrossEncoderReranker:
    """Обёртка над `fastembed` кросс-энкодером. Лениво грузит модель, как и эмбеддер."""

    def __init__(self, model_name: str, *, cache_path: str | None = None) -> None:
        """Подготавливает модель для сортировки результатов поиска."""
        self.model_name = model_name
        self._cache_path = cache_path
        self._model = None

    def _resolve(self):
        """Загружает модель сортировки при первом обращении."""
        if self._model is None:
            import os

            from fastembed.rerank.cross_encoder import TextCrossEncoder

            if self._cache_path:
                os.environ.setdefault("FASTEMBED_CACHE_PATH", self._cache_path)
            self._model = TextCrossEncoder(self.model_name)
        return self._model

    def rerank(self, query: str, documents: Sequence[str]) -> list[tuple[int, float]]:
        """Возвращает найденные тексты в порядке их соответствия запросу."""
        scores = list(self._resolve().rerank(query, list(documents)))
        ranked = sorted(enumerate(scores), key=lambda pair: pair[1], reverse=True)
        return [(index, float(score)) for index, score in ranked]
