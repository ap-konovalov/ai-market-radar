"""API агента: прогон, сохранение рекомендаций, Human Approval и изоляция проектов.

Прогон идёт по той же схеме, что в тестах поиска: подменённый контекст RAG (хеш-эмбеддер
и Qdrant в памяти), LLM — заглушка, поэтому нет ни сети, ни ключей, ни Docker.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.rag.dependencies import get_search_context
from app.core.config import Settings
from app.core.llm import StubLlm
from app.crawling.extractors.models import ExtractedProduct
from app.rag.embedder import HashingEmbedder
from app.rag.index import QdrantIndex
from app.rag.pipeline import make_retriever
from app.rag.service import SearchContext
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod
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


def _client(client: TestClient, context: SearchContext, monkeypatch=None) -> TestClient:
    """Контекст поиска — в память, LLM — заглушка: тесты идут без сети, даже с ключом."""
    client.app.dependency_overrides[get_search_context] = lambda: context
    if monkeypatch is not None:
        import app.api.routes.agents as agents_route

        monkeypatch.setattr(agents_route, "get_llm", lambda settings, tracer=None: StubLlm())
    return client


def _project(client: TestClient, name: str = "Агент") -> str:
    return client.post("/api/v1/projects", json={"name": name}).json()["id"]


def _source(client: TestClient, project_id: str, path: str, url: str) -> dict:
    return client.post(
        f"/api/v1/projects/{project_id}/sources/{path}",
        json={"display_name": url, "base_url": url},
    ).json()


def _listing(
    db: Session, *, source_id: str, title: str, price: str, slug: str, gtin: str, config: dict
) -> None:
    listing, _ = catalog_repo.upsert_listing(
        db,
        source_id=__import__("uuid").UUID(source_id),
        product=ExtractedProduct(
            title=title,
            product_url=f"http://s.example/{slug}",
            price=Decimal(price),
            currency="RUB",
            availability=AvailabilityStatus.MADE_TO_ORDER,
            method=ExtractionMethod.JSON_LD,
            sku=slug,
            gtin=gtin,
            config_attributes=config,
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


def _ready_project(client: TestClient, db: Session, name: str = "Агент") -> str:
    project_id = _project(client, name)
    own = _source(client, project_id, "store", "http://own.example")
    rival = _source(client, project_id, "competitors", "http://rival.example")
    _listing(
        db, source_id=own["id"], title="Альбом", price="12900.00",
        slug="own", gtin="4601234567893", config=RC1,
    )
    _listing(
        db, source_id=rival["id"], title="Альбом конкурента", price="11000.00",
        slug="rival", gtin="4601234567893", config=RC1,
    )
    client.post(f"/api/v1/projects/{project_id}/matches/run")
    return project_id


def test_run_returns_report_and_saves_recommendations(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Прогон отдаёт отчёт с рекомендациями и сохраняет их для Human Approval."""
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)

    response = client.post(
        f"/api/v1/projects/{project_id}/research/run",
        json={"question": "сравнить цены", "need_reviews": False},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["recommendations"]
    recommendation = body["recommendations"][0]
    assert recommendation["review_status"] == "approved"
    assert recommendation["status"] == "reviewed"
    assert recommendation["evidence_ids"]
    for evidence_id in recommendation["evidence_ids"]:
        assert evidence_id in body["evidence"]

    stored = client.get(f"/api/v1/projects/{project_id}/recommendations").json()
    assert stored["total"] == len(body["recommendations"])


def test_human_approval_changes_status(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Human Approval: пользователь принимает и отклоняет рекомендацию отдельными вызовами."""
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)
    run = client.post(
        f"/api/v1/projects/{project_id}/research/run",
        json={"need_reviews": False},
    ).json()
    recommendation_id = run["recommendations"][0]["recommendation_id"]

    approved = client.post(
        f"/api/v1/projects/{project_id}/recommendations/{recommendation_id}/decision",
        json={"approved": True, "note": "проверим цену в понедельник"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["decided_at"]

    rejected = client.post(
        f"/api/v1/projects/{project_id}/recommendations/{recommendation_id}/decision",
        json={"approved": False, "note": "передумали"},
    )
    assert rejected.json()["status"] == "rejected"


def test_recommendation_of_other_project_is_404(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Чужой id рекомендации не подтверждает её существования: 404, а не смена статуса."""
    _client(client, rag_context, monkeypatch)
    first = _ready_project(client, db_session, "Первый")
    second = _ready_project(client, db_session, "Второй")
    run = client.post(
        f"/api/v1/projects/{first}/research/run", json={"need_reviews": False}
    ).json()
    recommendation_id = run["recommendations"][0]["recommendation_id"]

    response = client.post(
        f"/api/v1/projects/{second}/recommendations/{recommendation_id}/decision",
        json={"approved": True},
    )

    assert response.status_code == 404


def test_insufficient_data_report(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """Пустой проект: прогон не падает, а говорит, что вывода не будет и почему."""
    _client(client, rag_context, monkeypatch)
    project_id = _project(client, "Пусто")

    body = client.post(
        f"/api/v1/projects/{project_id}/research/run", json={}
    ).json()

    assert body["status"] == "insufficient_data"
    assert body["recommendations"] == []
    assert body["data_quality"]["missing"]


def test_run_404_for_unknown_project(
    client: TestClient, rag_context: SearchContext, monkeypatch
) -> None:
    _client(client, rag_context, monkeypatch)
    assert client.post(
        f"/api/v1/projects/{__import__('uuid').uuid4()}/research/run", json={}
    ).status_code == 404


def test_runs_history(
    client: TestClient, db_session: Session, rag_context: SearchContext, monkeypatch
) -> None:
    """История прогонов: после двух запусков видно оба, у каждого — свои рекомендации."""
    _client(client, rag_context, monkeypatch)
    project_id = _ready_project(client, db_session)
    client.post(f"/api/v1/projects/{project_id}/research/run", json={"need_reviews": False})
    client.post(f"/api/v1/projects/{project_id}/research/run", json={"need_reviews": False})

    runs = client.get(f"/api/v1/projects/{project_id}/research/runs").json()

    assert len(runs) == 2
    assert all(run["finished_at"] for run in runs)
    assert all(run["recommendations"] >= 1 for run in runs)
