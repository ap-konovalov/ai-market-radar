"""Общие фикстуры тестов API: база в памяти и клиент без реального PostgreSQL.

Тесты запускаются в окружении без `.env`: если положиться на локальный `.env`, локально
всё зелёное, а в CI падает разрешение адресов `127.0.0.1`. Поэтому настройки подменяются
явно, а `get_settings` сбрасывается до и после каждого теста.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.storage.models  # noqa: F401  регистрирует таблицы в Base.metadata
from app.main import app
from app.storage.base import Base
from app.storage.db import get_db

# Локальные адреса тестовых сайтов должны быть разрешены, иначе сбор отзывов и каталога
# упрётся в проверку SSRF. Значения совпадают с `.env.example`; ключи LLM и Langfuse пусты.
TEST_ENV = {
    "APP_ENV": "local",
    "DEMO_ALLOWED_HOSTS": (
        "own-store,competitor-a,competitor-b,competitor-c,demo-sites,127.0.0.1,localhost"
    ),
    "LLM_API_KEY": "",
    "LANGFUSE_PUBLIC_KEY": "",
    "LANGFUSE_SECRET_KEY": "",
}


@pytest.fixture(autouse=True)
def test_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Настройки для тестов не зависят от наличия `.env` в рабочей папке."""
    from app.core.config import get_settings

    for name, value in TEST_ENV.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture
def db_session() -> Iterator[Session]:
    """Одна база SQLite в памяти на тест; StaticPool держит одно соединение для всех запросов."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with testing_session() as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    """Клиент API, у которого get_db отдаёт тестовую сессию вместо настоящей."""

    def override_get_db() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
