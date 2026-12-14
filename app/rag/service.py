"""Предоставляет поиск по текстам проекта веб-обработчикам."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.rag.evaluation import EvalSplit, RetrievalMetrics, evaluate_retrieval, load_gold
from app.rag.pipeline import IndexSummary, build_index, make_embedder, make_index, make_retriever

CAVEAT = (
    "Найдено по собранным текстам (отзывы и описания) этого проекта. "
    "Корпус синтетический: отзывы сгенерированы для демо, это не мнения реальных покупателей. "
    "Числа и цены система здесь не считает — поиск возвращает только тексты-основания."
)


@dataclass
class SearchContext:
    """Собранные зависимости для одного запроса: индекс, эмбеддер и поисковик."""

    embedder: object
    index: object
    retriever: object
    settings: Settings


def build_context(settings: Settings | None = None, *, embedder=None, index=None) -> SearchContext:
    """Готовит эмбеддер, индекс и поисковик. Тесты передают свои embedder/index."""
    settings = settings or get_settings()
    embedder = embedder or make_embedder(settings)
    index = index or make_index(settings, dim=embedder.dim)
    retriever = make_retriever(settings, embedder=embedder, index=index)
    return SearchContext(embedder=embedder, index=index, retriever=retriever, settings=settings)


def index_project(
    db: Session,
    project_id: uuid.UUID,
    *,
    settings: Settings | None = None,
    embedder=None,
    index=None,
    recreate: bool = True,
) -> IndexSummary:
    """Заново создаёт поисковые данные проекта на основе базы."""
    return build_index(
        db,
        project_id,
        settings=settings,
        embedder=embedder,
        index=index,
        recreate=recreate,
    )


def evaluate_project(
    project_id: uuid.UUID,
    retriever,
    *,
    split: EvalSplit = "holdout",
    k: int = 10,
) -> RetrievalMetrics:
    """Сверяет поиск проекта с эталонными примерами retrieval."""
    return evaluate_retrieval(
        retriever,
        str(project_id),
        load_gold(split),
        k=k,
        split=split,
    )


