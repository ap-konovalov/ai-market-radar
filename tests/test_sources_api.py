"""Тесты CRUD API источников и изоляции по project."""

from typing import Any

from fastapi.testclient import TestClient


def _project(client: TestClient, name: str = "Демо-магазин") -> str:
    return client.post("/api/v1/projects", json={"name": name}).json()["id"]


def _add_store(
    client: TestClient, project_id: str, url: str = "https://shop.example"
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project_id}/sources/store",
        json={"display_name": "Свой магазин", "base_url": url},
    )
    assert response.status_code == 201
    return response.json()


def test_add_own_store_and_read_it_back(client: TestClient) -> None:
    """Источник добавляется с типом own_store и читается по id."""
    project_id = _project(client)
    source = _add_store(client, project_id)

    assert source["source_type"] == "own_store"
    assert source["status"] == "draft"
    assert source["project_id"] == project_id

    response = client.get(f"/api/v1/projects/{project_id}/sources/{source['id']}")
    assert response.status_code == 200
    assert response.json() == source


def test_add_competitor_has_its_own_type(client: TestClient) -> None:
    """Маршрут competitors проставляет тип competitor_website, а не берёт его из тела."""
    project_id = _project(client)
    response = client.post(
        f"/api/v1/projects/{project_id}/sources/competitors",
        json={"display_name": "Конкурент", "base_url": "https://competitor.example"},
    )

    assert response.status_code == 201
    assert response.json()["source_type"] == "competitor_website"


def test_duplicate_source_returns_409(client: TestClient) -> None:
    """Повторное добавление того же URL в тот же project блокируется базой."""
    project_id = _project(client)
    _add_store(client, project_id)

    response = client.post(
        f"/api/v1/projects/{project_id}/sources/store",
        json={"display_name": "Дубль", "base_url": "https://shop.example"},
    )

    assert response.status_code == 409


def test_same_url_in_different_projects_is_allowed(client: TestClient) -> None:
    """Ограничение уникальности живёт внутри проекта, а не глобально."""
    first = _project(client, "Первый")
    second = _project(client, "Второй")
    _add_store(client, first)

    assert _add_store(client, second)["project_id"] == second


def test_source_is_invisible_from_another_project(client: TestClient) -> None:
    """Чужой источник недоступен и не попадает в список — фильтр по project_id."""
    first = _project(client, "Первый")
    second = _project(client, "Второй")
    source = _add_store(client, first)

    assert client.get(f"/api/v1/projects/{second}/sources/{source['id']}").status_code == 404
    assert client.get(f"/api/v1/projects/{second}/sources").json() == []


def test_list_sources_can_be_filtered_by_type(client: TestClient) -> None:
    """Фильтр source_type отдаёт только нужный тип."""
    project_id = _project(client)
    _add_store(client, project_id)
    client.post(
        f"/api/v1/projects/{project_id}/sources/competitors",
        json={"display_name": "Конкурент", "base_url": "https://competitor.example"},
    )

    response = client.get(
        f"/api/v1/projects/{project_id}/sources",
        params={"source_type": "competitor_website"},
    )

    assert response.status_code == 200
    assert [item["source_type"] for item in response.json()] == ["competitor_website"]


def test_source_without_url_and_external_id_returns_422(client: TestClient) -> None:
    """Источник без адреса и без внешнего id опросить нечем — Pydantic отклоняет его."""
    project_id = _project(client)
    response = client.post(
        f"/api/v1/projects/{project_id}/sources/store", json={"display_name": "Без адреса"}
    )

    assert response.status_code == 422


def test_sources_of_unknown_project_return_404(client: TestClient) -> None:
    """Добавление источника к несуществующему проекту невозможно."""
    response = client.post(
        "/api/v1/projects/00000000-0000-0000-0000-000000000000/sources/store",
        json={"display_name": "Никто", "base_url": "https://nobody.example"},
    )

    assert response.status_code == 404


def test_patch_and_delete_source(client: TestClient) -> None:
    """Статус меняется через PATCH, после DELETE источник исчезает."""
    project_id = _project(client)
    source = _add_store(client, project_id)

    patched = client.patch(
        f"/api/v1/projects/{project_id}/sources/{source['id']}", json={"status": "active"}
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "active"

    deleted = client.delete(f"/api/v1/projects/{project_id}/sources/{source['id']}")
    assert deleted.status_code == 204
    gone = client.get(f"/api/v1/projects/{project_id}/sources/{source['id']}")
    assert gone.status_code == 404
