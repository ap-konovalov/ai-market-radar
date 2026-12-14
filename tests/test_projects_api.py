"""Тесты CRUD API проекта и бизнес-профиля."""

from typing import Any

from fastapi.testclient import TestClient


def _create_project(client: TestClient, name: str = "Демо-магазин") -> dict[str, Any]:
    response = client.post("/api/v1/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()


def test_create_and_read_project(client: TestClient) -> None:
    """Созданный проект читается по id, id и created_at ставит сервер."""
    created = _create_project(client)

    assert created["name"] == "Демо-магазин"
    assert created["plan"] is None
    assert created["created_at"]

    response = client.get(f"/api/v1/projects/{created['id']}")
    assert response.status_code == 200
    assert response.json() == created


def test_list_projects(client: TestClient) -> None:
    """Список содержит всех созданных проектов."""
    _create_project(client, "Первый")
    _create_project(client, "Второй")

    response = client.get("/api/v1/projects")

    assert response.status_code == 200
    assert [item["name"] for item in response.json()] == ["Первый", "Второй"]


def test_read_unknown_project_returns_404(client: TestClient) -> None:
    """Несуществующий id даёт 404, а не пустой объект."""
    response = client.get("/api/v1/projects/00000000-0000-0000-0000-000000000000")

    assert response.status_code == 404


def test_update_project_changes_only_given_fields(client: TestClient) -> None:
    """PATCH не обнуляет поле, которого нет в теле."""
    project = _create_project(client)
    client.patch(f"/api/v1/projects/{project['id']}", json={"plan": "pro"})

    response = client.patch(f"/api/v1/projects/{project['id']}", json={"name": "Новое имя"})

    assert response.status_code == 200
    assert response.json()["name"] == "Новое имя"
    assert response.json()["plan"] == "pro"


def test_delete_project_removes_it(client: TestClient) -> None:
    """После DELETE проект недоступен."""
    project = _create_project(client)

    assert client.delete(f"/api/v1/projects/{project['id']}").status_code == 204
    assert client.get(f"/api/v1/projects/{project['id']}").status_code == 404


def test_business_profile_created_then_replaced(client: TestClient) -> None:
    """Первый POST создаёт анкету (201), второй заменяет поля (200), профиль остаётся один."""
    project = _create_project(client)
    url = f"/api/v1/projects/{project['id']}/business-profile"
    payload = {
        "business_name": "Кожа и буквы",
        "categories_of_interest": ["photo_albums"],
        "business_goals": ["найти недопредставленные товары"],
    }

    created = client.post(url, json=payload)
    repeated = client.post(url, json={**payload, "business_name": "Кожа и буквы 2"})

    assert created.status_code == 201
    assert repeated.status_code == 200
    assert repeated.json()["id"] == created.json()["id"]
    assert repeated.json()["business_name"] == "Кожа и буквы 2"
    assert repeated.json()["categories_of_interest"] == ["photo_albums"]


def test_business_profile_of_unknown_project_returns_404(client: TestClient) -> None:
    """Анкету нельзя повесить на несуществующего проекта."""
    response = client.post(
        "/api/v1/projects/00000000-0000-0000-0000-000000000000/business-profile",
        json={"business_name": "Никто"},
    )

    assert response.status_code == 404
