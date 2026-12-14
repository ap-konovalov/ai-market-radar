"""Тесты подключения к PostgreSQL."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.storage.db import SessionLocal, engine


@pytest.fixture
def session():
    try:
        with engine.connect() as conn:
            conn.execute(text("select 1"))
    except OperationalError:
        pytest.skip("PostgreSQL недоступен: выполни docker compose up -d")

    with SessionLocal() as s:
        yield s


def test_database_is_reachable(session) -> None:
    assert session.execute(text("select 1")).scalar() == 1


def test_migrations_table_exists(session) -> None:
    result = session.execute(
        text("select version_num from alembic_version"),
    ).scalar()

    assert result is not None
