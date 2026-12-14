"""Проверяет весь путь работы приложения через запущенный сервер."""

from __future__ import annotations

import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
SOURCES = [
    ("store", "Свой магазин", "http://own-store"),
    ("competitors", "Конкурент A", "http://competitor-a"),
    ("competitors", "Конкурент B", "http://competitor-b"),
    ("competitors", "Конкурент C", "http://competitor-c"),
]


def step(name: str, value: object) -> None:
    """Печать шага: одна строка, без служебного шума."""
    print(f"[ok] {name}: {value}")


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=180) as api:
        health = api.get("/health")
        health.raise_for_status()
        step("health", health.json()["status"])

        project = api.post("/api/v1/projects", json={"name": "Smoke clean room"}).json()
        project_id = project["id"]
        step("проект", project_id)

        for kind, title, url in SOURCES:
            created = api.post(
                f"/api/v1/projects/{project_id}/sources/{kind}",
                json={"display_name": title, "base_url": url},
            )
            created.raise_for_status()
        step("источники", len(SOURCES))

        sync = api.post(f"/api/v1/projects/{project_id}/sync", timeout=600)
        sync.raise_for_status()
        step("сбор", f"проверено источников: {len(sync.json()['outcomes'])}")
        catalog = api.get(f"/api/v1/projects/{project_id}/catalog").json()
        cards = catalog["total"]
        if cards < 20:
            raise SystemExit(f"каталог пуст: {cards} карточек")
        step("каталог", f"{cards} карточек, {catalog['by_method']}")

        matches = api.get(f"/api/v1/projects/{project_id}/matches").json()
        
        
        
        comparable = [
            item for item in matches["items"]
            if item["status"] == "suggested" and item["relation"] == "comparable"
        ]
        for item in comparable:
            api.post(
                f"/api/v1/projects/{project_id}/matches/{item['match_id']}/decision",
                json={"status": "confirmed", "reviewed_by": "smoke"},
            )
        step(
            "сопоставление",
            f"{matches['total']} пар, {matches['by_relation']}, "
            f"подтверждено сравнимым {len(comparable)}",
        )

        for _, _, url in SOURCES:
            sources = api.get(f"/api/v1/projects/{project_id}/sources").json()
            source = next(item for item in sources if item["base_url"] == url)
            api.post(f"/api/v1/projects/{project_id}/reviews/sources/{source['id']}/ingest")
        summary = api.get(f"/api/v1/projects/{project_id}/reviews/summary").json()
        sample = summary["sample"]
        step("отзывы", f"{sample['reviews_total']} отзывов, {sample['sources']}")

        indexed = api.post(
            f"/api/v1/projects/{project_id}/search/index",
            json={"recreate": True},
            timeout=900,
        ).json()
        step("RAG-индекс", f"{indexed['total']} фрагментов ({indexed['embedder']})")

        run = api.post(
            f"/api/v1/projects/{project_id}/research/run",
            json={
                "question": "полный обзор категории",
                "need_prices": True,
                "need_reviews": True,
            },
            timeout=600,
        ).json()
        step(
            "прогон агента",
            f"статус {run['status']}, {len(run['recommendations'])} рекомендаций, "
            f"{len(run['rejected'])} отклонено, итераций {run['iterations']}",
        )
        
        if run["status"] not in {"completed", "approved"}:
            raise SystemExit(f"граф не выдал вывод: {run['status']}, {run['errors']}")

        report = api.get(f"/api/v1/projects/{project_id}/reports/current").json()
        compared = report["benchmark"]["summary"]["compared"]
        step("отчёт", f"сравнено товаров {compared}")

    print("smoke пройден")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
