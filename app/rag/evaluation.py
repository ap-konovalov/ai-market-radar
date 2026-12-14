"""Оценивает качество ранжирования на размеченных запросах."""

from __future__ import annotations

import json
from pathlib import Path
from statistics import mean
from typing import Literal

from pydantic import BaseModel, Field

from app.rag.retriever import Retriever
from app.rag.schema import SearchFilters

EvalSplit = Literal["development", "holdout", "all"]
_GOLD_PATH = Path(__file__).resolve().parents[2] / "evaluation-data" / "retrieval_gold.jsonl"


class GoldQuery(BaseModel):
    """Один тестовый запрос и список релевантных фрагментов."""

    query_id: str
    query: str = Field(min_length=1)
    aspect: str
    split: Literal["development", "holdout"]
    relevant_chunk_ids: list[str] = Field(min_length=1)


class QueryMetrics(BaseModel):
    """Метрики поиска для одного эталонного запроса."""

    query_id: str
    query: str
    aspect: str
    recall: float
    precision: float
    reciprocal_rank: float
    hits_total: int
    relevant_found: int
    relevant_total: int


class RetrievalMetrics(BaseModel):
    """Сводка макро-метрик и подробности по каждому запросу."""

    split: EvalSplit
    k: int
    queries: int
    recall: float
    precision: float
    mrr: float
    relevant_found: int
    relevant_total: int
    per_query: list[QueryMetrics]


def load_gold(split: EvalSplit = "all", path: Path | None = None) -> list[GoldQuery]:
    """Загружает набор запросов, проверяя формат JSONL и выбранное разделение."""
    if split not in {"development", "holdout", "all"}:
        raise ValueError(f"неизвестный split: {split}")
    gold_path = path or _GOLD_PATH
    if not gold_path.is_file():
        raise FileNotFoundError(f"не найден эталон retrieval: {gold_path}")

    rows: list[GoldQuery] = []
    for line_number, line in enumerate(gold_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(GoldQuery.model_validate(json.loads(line)))
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"ошибка в {gold_path}:{line_number}: {exc}") from exc
    if not rows:
        raise ValueError(f"эталон retrieval пуст: {gold_path}")
    return rows if split == "all" else [row for row in rows if row.split == split]


def evaluate_retrieval(
    retriever: Retriever,
    project_id: str,
    gold: list[GoldQuery],
    *,
    k: int = 10,
    split: EvalSplit = "all",
) -> RetrievalMetrics:
    """Ищет первые K результатов по каждому запросу и считает метрики ранжирования."""
    if not 1 <= k <= 50:
        raise ValueError("k должен быть от 1 до 50")
    if not gold:
        raise ValueError("для оценки нужен хотя бы один эталонный запрос")

    per_query: list[QueryMetrics] = []
    for item in gold:
        hits = retriever.search(
            item.query,
            SearchFilters(
                project_id=project_id,
                document_types=["review"],
                aspects=[item.aspect],
            ),
            limit=k,
        )
        relevant = set(item.relevant_chunk_ids)
        found_positions = [
            position for position, hit in enumerate(hits[:k], 1) if hit.chunk_id in relevant
        ]
        found = len(found_positions)
        per_query.append(
            QueryMetrics(
                query_id=item.query_id,
                query=item.query,
                aspect=item.aspect,
                recall=found / len(relevant),
                precision=found / k,
                reciprocal_rank=1 / found_positions[0] if found_positions else 0.0,
                hits_total=len(hits[:k]),
                relevant_found=found,
                relevant_total=len(relevant),
            )
        )
    return RetrievalMetrics(
        split=split,
        k=k,
        queries=len(per_query),
        recall=mean(row.recall for row in per_query),
        precision=mean(row.precision for row in per_query),
        mrr=mean(row.reciprocal_rank for row in per_query),
        relevant_found=sum(row.relevant_found for row in per_query),
        relevant_total=sum(row.relevant_total for row in per_query),
        per_query=per_query,
    )


def evaluate_project(
    retriever: Retriever,
    project_id: str,
    *,
    split: EvalSplit = "holdout",
    k: int = 10,
) -> RetrievalMetrics:
    """Оценивает индекс проекта на development, holdout или полном наборе."""
    return evaluate_retrieval(
        retriever,
        project_id,
        load_gold(split),
        k=k,
        split=split,
    )
