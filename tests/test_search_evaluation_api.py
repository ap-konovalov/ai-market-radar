"""API оценки поиска привязана к проекту и валидирует параметры."""

import uuid
from types import SimpleNamespace

from app.rag.dependencies import get_search_context


class EmptyRetriever:
    def search(self, query, filters, *, limit=None):
        return []


def test_retrieval_evaluation_endpoint(client):
    project_id = client.post("/api/v1/projects", json={"name": "Оценка поиска"}).json()["id"]
    client.app.dependency_overrides[get_search_context] = lambda: SimpleNamespace(
        retriever=EmptyRetriever()
    )

    response = client.get(
        f"/api/v1/projects/{project_id}/search/evaluation",
        params={"split": "holdout", "k": 5},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["split"] == "holdout"
    assert body["k"] == 5
    assert body["queries"] == 8
    assert body["recall"] == body["precision"] == body["mrr"] == 0
    assert len(body["per_query"]) == 8


def test_retrieval_evaluation_requires_existing_project(client):
    client.app.dependency_overrides[get_search_context] = lambda: SimpleNamespace(
        retriever=EmptyRetriever()
    )
    response = client.get(f"/api/v1/projects/{uuid.uuid4()}/search/evaluation")
    assert response.status_code == 404


def test_retrieval_evaluation_validates_split_and_k(client):
    project_id = client.post("/api/v1/projects", json={"name": "Параметры"}).json()["id"]
    client.app.dependency_overrides[get_search_context] = lambda: SimpleNamespace(
        retriever=EmptyRetriever()
    )
    assert (
        client.get(
            f"/api/v1/projects/{project_id}/search/evaluation", params={"split": "unknown"}
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"/api/v1/projects/{project_id}/search/evaluation", params={"k": 100}
        ).status_code
        == 422
    )
