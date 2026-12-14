"""Строит эталонные запросы retrieval из разметки синтетических отзывов."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "demo-sites" / "reviews.json"
TARGET = ROOT / "evaluation-data" / "retrieval_gold.jsonl"

QUERIES: dict[str, tuple[str, str]] = {
    "leather_quality": (
        "Что покупатели говорят о качестве кожи и материала?",
        "Есть ли в отзывах похвала или жалобы на кожаную обложку?",
    ),
    "embossing_quality": (
        "Что пишут о качестве тиснения, гравировки и монограммы?",
        "Есть ли проблемы с надписями и персонализацией изделий?",
    ),
    "production_time": (
        "Что покупатели говорят о сроках изготовления заказа?",
        "Были ли задержки или заказ изготовили вовремя?",
    ),
    "matches_layout": (
        "Совпала ли готовая книга с макетом и разметкой?",
        "Что пишут о соответствии результата согласованному макету?",
    ),
    "packaging": (
        "В каком состоянии приходят упаковка и коробка?",
        "Есть ли жалобы на повреждённую упаковку при доставке?",
    ),
    "communication": (
        "Как покупатели оценивают общение с менеджером?",
        "Отвечали ли сотрудники на вопросы и помогали с заказом?",
    ),
    "delivery": (
        "Что пишут о доставке, курьере и получении заказа?",
        "Были ли проблемы с доставкой посылки?",
    ),
    "price": (
        "Как покупатели оценивают цену и стоимость изделий?",
        "Считают ли клиенты цену оправданной или завышенной?",
    ),
}


def build_rows(reviews: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Создаёт две формулировки на аспект с единым эталоном релевантных отзывов."""
    relevant_by_aspect: dict[str, list[str]] = {aspect: [] for aspect in QUERIES}
    for review in reviews:
        if review.get("injection"):
            continue
        site = review.get("site_slug")
        review_id = review.get("review_id")
        if not site or not review_id:
            continue
        chunk_id = f"review:{site}:{review_id}"
        for label in {item.get("aspect") for item in review.get("aspects", [])}:
            if label in relevant_by_aspect:
                relevant_by_aspect[label].append(chunk_id)

    rows: list[dict[str, Any]] = []
    for aspect, phrasings in QUERIES.items():
        ids = sorted(set(relevant_by_aspect[aspect]))
        if not ids:
            raise ValueError(f"для аспекта {aspect} не найдено эталонных отзывов")
        for phrasing_index, query in enumerate(phrasings):
            rows.append(
                {
                    "query_id": f"{aspect}-{phrasing_index + 1}",
                    "query": query,
                    "aspect": aspect,
                    "split": "development" if phrasing_index == 0 else "holdout",
                    "relevant_chunk_ids": ids,
                }
            )
    return rows


def main() -> int:
    """Проверяет наличие исходного корпуса и записывает JSON Lines-эталон."""
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    reviews = source.get("reviews", [])
    rows = build_rows(reviews)
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    print(f"Создано {len(rows)} запросов: {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
