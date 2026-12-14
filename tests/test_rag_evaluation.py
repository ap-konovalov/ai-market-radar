"""Эталонные метрики retrieval: формат набора и расчёт ранжирования."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.rag.evaluation import (
    GoldQuery,
    evaluate_retrieval,
    load_gold,
)
from evaluation.build_retrieval_gold import build_rows


class StubRetriever:
    """Возвращает заранее заданные результаты и запоминает условия поиска."""

    def __init__(self, hits: list[str]) -> None:
        self.hits = hits
        self.calls: list[tuple[str, object, int | None]] = []

    def search(self, query, filters, *, limit=None):
        self.calls.append((query, filters, limit))
        return [
            SimpleNamespace(chunk_id=chunk_id, date=date(2026, 1, 1), source_url="https://x.test")
            for chunk_id in self.hits[:limit]
        ]


def test_metrics_use_k_and_rank_first_relevant_result() -> None:
    gold = [
        GoldQuery(
            query_id="q1",
            query="кожа",
            aspect="leather_quality",
            split="holdout",
            relevant_chunk_ids=["b", "c"],
        )
    ]
    retriever = StubRetriever(["irrelevant", "b", "c"])

    result = evaluate_retrieval(retriever, "project-a", gold, k=2, split="holdout")

    assert result.recall == 0.5
    assert result.precision == 0.5
    assert result.mrr == 0.5
    assert result.per_query[0].hits_total == 2
    assert retriever.calls[0][2] == 2
    filters = retriever.calls[0][1]
    assert filters.project_id == "project-a"
    assert filters.document_types == ["review"]
    assert filters.aspects == ["leather_quality"]


def test_load_gold_has_eight_queries_in_each_split() -> None:
    assert len(load_gold("development")) == 8
    assert len(load_gold("holdout")) == 8
    assert len(load_gold("all")) == 16


def test_gold_loader_rejects_malformed_row(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text('{"query_id": "q1"}\n', encoding="utf-8")

    with pytest.raises(ValueError, match="ошибка в"):
        load_gold("all", path)


def test_generator_uses_stable_review_ids_and_skips_injections() -> None:
    rows = build_rows(
        [
            {
                "site_slug": "own-store",
                "review_id": "rv-1",
                "aspects": [
                    {"aspect": aspect}
                    for aspect in (
                        "leather_quality",
                        "embossing_quality",
                        "production_time",
                        "matches_layout",
                        "packaging",
                        "communication",
                        "delivery",
                        "price",
                    )
                ],
            },
            {
                "site_slug": "own-store",
                "review_id": "rv-injection",
                "injection": True,
                "aspects": [{"aspect": "leather_quality"}],
            },
        ]
    )
    leather = [row for row in rows if row["aspect"] == "leather_quality"]

    assert len(leather) == 2
    assert leather[0]["relevant_chunk_ids"] == ["review:own-store:rv-1"]
    assert leather[0]["split"] == "development"
    assert leather[1]["split"] == "holdout"
