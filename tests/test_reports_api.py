"""Отчёт, сравнение прогонов и сводка оценки (этап 11): API без сети и LLM.

Проверяется то, что видит бизнес-пользователь: отчёт собирается по сохранённому прогону,
доказательства остаются в нём после запроса, сравнение двух прогонов считает разницу,
а изоляция проектов держится на пути.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.llm import StubLlm
from app.crawling.extractors.models import ExtractedProduct
from app.rag.dependencies import get_search_context
from app.rag.embedder import HashingEmbedder
from app.rag.index import QdrantIndex
from app.rag.pipeline import make_retriever
from app.rag.service import SearchContext
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod
from app.storage.repositories import agents as agents_repo
from app.storage.repositories import catalog as catalog_repo

RC1 = {
    "product_type": "photo_album",
    "format": "A4",
    "cover_material": "natural_leather",
    "volume_pages": 40,
    "personalization": "none",
}


@pytest.fixture
def rag_context() -> SearchContext:
    settings = Settings(_env_file=None, rag_embedder="hashing", rag_embedding_dim=128)
    embedder = HashingEmbedder(dim=128)
    index = QdrantIndex(location=":memory:", dim=embedder.dim)
    index.recreate()
    return SearchContext(
        embedder=embedder,
        index=index,
        retriever=make_retriever(settings, embedder=embedder, index=index),
        settings=settings,
    )


def _client(client: TestClient, context: SearchContext, monkeypatch) -> TestClient:
    client.app.dependency_overrides[get_search_context] = lambda: context
    import app.api.routes.agents as agents_route

    monkeypatch.setattr(agents_route, "get_llm", lambda settings, tracer=None: StubLlm())
    return client


def _listing(
    db: Session, *, source_id: str, title: str, price: str, slug: str, gtin: str | None
) -> None:
    listing, _ = catalog_repo.upsert_listing(
        db,
        source_id=UUID(source_id),
        product=ExtractedProduct(
            title=title,
            product_url=f"http://s.example/{slug}",
            price=Decimal(price),
            currency="RUB",
            availability=AvailabilityStatus.MADE_TO_ORDER,
            method=ExtractionMethod.JSON_LD,
            sku=slug,
            gtin=gtin,
            config_attributes=RC1,
        ),
    )
    catalog_repo.add_offer_snapshot(
        db,
        listing=listing,
        price=Decimal(price),
        currency="RUB",
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=7,
        source_url=listing.product_url,
    )
    if price != "12900.00":
        return
    # Второй снимок своей карточки: без него графика динамики нет.
    catalog_repo.add_offer_snapshot(
        db,
        listing=listing,
        price=Decimal("13400.00"),
        currency="RUB",
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=7,
        source_url=listing.product_url,
    )


def _ready_project(client: TestClient, db: Session, name: str = "Отчёт") -> str:
    project_id = client.post("/api/v1/projects", json={"name": name}).json()["id"]
    own = client.post(
        f"/api/v1/projects/{project_id}/sources/store",
        json={"display_name": "Свой", "base_url": "http://own.example"},
    ).json()
    rival = client.post(
        f"/api/v1/projects/{project_id}/sources/competitors",
        json={"display_name": "Конкурент", "base_url": "http://rival.example"},
    ).json()
    _listing(db, source_id=own["id"], title="Альбом", price="12900.00",
             slug="own", gtin="4601234567893")
    _listing(db, source_id=rival["id"], title="Альбом конкурента", price="11000.00",
             slug="rival", gtin="4601234567893")
    client.post(f"/api/v1/projects/{project_id}/matches/run")
    return project_id


def _run(client: TestClient, project_id: str, question: str) -> dict:
    response = client.post(
        f"/api/v1/projects/{project_id}/research/run",
        json={"question": question, "need_reviews": False},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_report_has_project_summary_and_run_recommendations(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Отчёт собирает цены, отзывы и рекомендации прогона с доказательствами."""
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)
    run = _run(client, project_id, "сравнить цены")

    body = client.get(f"/api/v1/projects/{project_id}/reports/current").json()

    assert body["benchmark"]["summary"]["compared"] == 1
    assert body["reviews"]["sample"]["reviews_total"] == 0
    assert body["run"]["run_id"] == run["run_id"]
    titles = [item["title"] for item in body["run"]["recommendations"]]
    assert titles
    first = body["run"]["recommendations"][0]
    assert first["evidence"]
    assert all(item["source_url"] for item in first["evidence"])


def test_report_keeps_evidence_after_request(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Доказательства хранятся в прогоне: отчёт открывается позже без повторного прогона."""
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)
    run = _run(client, project_id, "сравнить цены")

    explicit = client.get(
        f"/api/v1/projects/{project_id}/reports/current", params={"run_id": run["run_id"]}
    ).json()

    evidence_ids = {
        evidence["evidence_id"]
        for item in explicit["run"]["recommendations"]
        for evidence in item["evidence"]
    }
    assert evidence_ids
    assert set(run["evidence"]) == evidence_ids


def test_report_without_runs_is_still_readable(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Проект без прогонов: отчёт строится, а раздел рекомендаций пустой, а не 404."""
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)

    body = client.get(f"/api/v1/projects/{project_id}/reports/current").json()

    assert body["run"] is None
    assert body["benchmark"]["price"]


def test_unknown_run_id_is_404(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)

    response = client.get(
        f"/api/v1/projects/{project_id}/reports/current",
        params={"run_id": "11111111-1111-1111-1111-111111111111"},
    )

    assert response.status_code == 404


def test_price_series_needs_two_snapshots(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """График динамики показывает только карточки с двумя и более снимками."""
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)

    body = client.get(f"/api/v1/projects/{project_id}/reports/prices").json()

    assert len(body["series"]) == 1
    series = body["series"][0]
    assert series["title"] == "Альбом"
    assert [point["price"] for point in series["points"]] == [12900.0, 13400.0]


def test_compare_two_runs_counts_and_titles(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Сравнение прогонов: метрики рядом, пересечение и разница по заголовкам."""
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)
    first = _run(client, project_id, "сравнить цены")
    second = _run(client, project_id, "сравнить цены")
    for item in agents_repo.list_recommendations(
        db_session, UUID(project_id), run_id=UUID(second["run_id"])
    ):
        item.title = "  " + item.title.upper().replace(" ", "   ") + "  "
    db_session.commit()

    response = client.get(
        f"/api/v1/projects/{project_id}/reports/compare",
        params={"left": first["run_id"], "right": second["run_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["left"]["recommendations"] == len(first["recommendations"])
    assert body["only_left"] == []
    assert body["only_right"] == []
    assert len(body["same_recommendations"]) == len(first["recommendations"])
    assert body["same_recommendations"] == sorted(body["same_recommendations"])


def test_compare_with_foreign_run_is_404(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Прогон другого проекта не виден: 404 вместо чужих цифр."""
    _client(client, rag_context, monkeypatch)
    mine = _ready_project(client, db_session, "Мой")
    other = _ready_project(client, db_session, "Чужой")
    my_run = _run(client, mine, "сравнить цены")
    foreign_run = _run(client, other, "сравнить цены")

    response = client.get(
        f"/api/v1/projects/{mine}/reports/compare",
        params={"left": my_run["run_id"], "right": foreign_run["run_id"]},
    )

    assert response.status_code == 404


def test_report_of_other_project_has_no_data(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Отчёт второго проекта не содержит товаров первого."""
    _client(client, rag_context, monkeypatch)
    _ready_project(client, db_session, "Первый")
    second = client.post("/api/v1/projects", json={"name": "Второй"}).json()["id"]

    body = client.get(f"/api/v1/projects/{second}/reports/current").json()

    assert body["benchmark"]["price"] == []
    assert body["benchmark"]["summary"]["compared"] == 0
    assert body["run"] is None
