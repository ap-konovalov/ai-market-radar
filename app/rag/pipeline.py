"""Создаёт поисковый индекс из отзывов и описаний товаров."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.rag.chunking import build_corpus
from app.rag.embedder import Embedder, create_embedder
from app.rag.index import QdrantIndex
from app.rag.retriever import CrossEncoderReranker, RetrievalConfig, Retriever


@dataclass
class IndexSummary:
    """Итог индексации: сколько фрагментов и по каким типам записано."""

    reviews: int = 0
    products: int = 0
    by_type: dict[str, int] = field(default_factory=dict)
    total: int = 0


def make_embedder(settings: Settings) -> Embedder:
    """Эмбеддер по настройкам: e5 (ONNX) или детерминированный хэш для тестов и офлайна."""
    return create_embedder(
        settings.rag_embedder,
        model_name=settings.rag_embedding_model,
        dim=settings.rag_embedding_dim,
        cache_path=settings.fastembed_cache_path,
        batch_size=settings.rag_batch_size,
    )


def make_index(settings: Settings, *, dim: int | None = None) -> QdrantIndex:
    """Индекс по настройкам. Для тестов передаётся `location` напрямую в QdrantIndex."""
    return QdrantIndex(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key,
        collection=settings.qdrant_collection,
        dim=dim or settings.rag_embedding_dim,
    )


def build_index(
    db: Session,
    project_id: uuid.UUID,
    *,
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    index: QdrantIndex | None = None,
    recreate: bool = True,
) -> IndexSummary:
    """Разбивает тексты проекта на части, подготавливает их и сохраняет для поиска."""
    settings = settings or get_settings()
    embedder = embedder or make_embedder(settings)
    index = index or make_index(settings, dim=embedder.dim)

    chunks = build_corpus(db, project_id, df_threshold=settings.rag_template_df_threshold)
    vectors = embedder.embed_passages([chunk.text for chunk in chunks]) if chunks else []

    if recreate:
        index.recreate()
    else:
        index.ensure()
    index.upsert(chunks, vectors)

    by_type: dict[str, int] = {}
    for chunk in chunks:
        by_type[chunk.document_type] = by_type.get(chunk.document_type, 0) + 1
    return IndexSummary(
        reviews=by_type.get("review", 0),
        products=by_type.get("product_description", 0),
        by_type=by_type,
        total=len(chunks),
    )


def make_retriever(
    settings: Settings | None = None,
    *,
    embedder: Embedder | None = None,
    index: QdrantIndex | None = None,
) -> Retriever:
    """Готовый поисковик по настройкам: эмбеддер, индекс и (если включён) reranker."""
    settings = settings or get_settings()
    embedder = embedder or make_embedder(settings)
    index = index or make_index(settings, dim=embedder.dim)
    reranker = (
        CrossEncoderReranker(settings.rag_rerank_model, cache_path=settings.fastembed_cache_path)
        if settings.rag_enable_rerank
        else None
    )
    config = RetrievalConfig(
        dense_k=settings.rag_dense_k,
        lexical_k=settings.rag_lexical_k,
        rrf_k=settings.rag_rrf_k,
        limit=settings.rag_default_k,
        enable_rerank=settings.rag_enable_rerank,
        rerank_candidates=settings.rag_rerank_candidates,
    )
    return Retriever(index, embedder, reranker=reranker, config=config)
