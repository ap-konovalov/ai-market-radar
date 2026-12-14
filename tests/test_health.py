"""Тесты сервисного эндпоинта /health."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_contains_health() -> None:
    schema = client.get("/openapi.json").json()

    assert "/health" in schema["paths"]
