"""Синхронизация проекта: отказ одного источника не мешает остальным."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.catalog import sync as sync_module
from app.catalog.sync import SourceOutcome, sync_project
from app.storage.models import Project, Source
from app.storage.models.enums import SourceType
from app.storage.repositories import catalog as catalog_repo
from app.storage.repositories import sources as sources_repo


def _project_with_sources(db_session: Session, count: int = 3) -> tuple[Project, list[Source]]:
    """Проект с тремя источниками: свой магазин и два конкурента."""
    project = Project(name="Синхронизация")
    db_session.add(project)
    db_session.commit()

    sources = [
        sources_repo.create_source(
            db_session,
            project_id=project.id,
            source_type=SourceType.OWN_STORE if index == 0 else SourceType.COMPETITOR_WEBSITE,
            values={
                "display_name": f"Источник {index}",
                "base_url": f"http://rival-{index}.example",
            },
        )
        for index in range(count)
    ]
    return project, sources


def test_one_failing_source_does_not_stop_the_others(
    db_session: Session, monkeypatch
) -> None:
    """Первый источник падает — второй и третий всё равно собираются."""

    def fake_sync_source(db, *, project_id, source):
        if source.display_name == "Источник 0":
            raise RuntimeError("сеть отвалилась")
        return SourceOutcome(
            source_id=source.id,
            source_title=source.display_name,
            source_role="competitor",
            ok=True,
            listings_created=2,
        )

    monkeypatch.setattr(sync_module, "sync_source", fake_sync_source)
    project, _ = _project_with_sources(db_session)

    result = sync_project(db_session, project_id=project.id)

    assert len(result.outcomes) == 3
    assert result.failed_sources == 1
    failed = next(outcome for outcome in result.outcomes if not outcome.ok)
    assert "сеть отвалилась" in (failed.error or "")
    assert result.total_listings == 4


def test_source_without_base_url_is_reported_not_raised(db_session: Session) -> None:
    """Источник без адреса даёт понятную ошибку в итоге, а не исключение наружу."""
    project = Project(name="Без адреса")
    db_session.add(project)
    db_session.commit()
    source = Source(
        project_id=project.id,
        source_type=SourceType.COMPETITOR_WEBSITE,
        external_id="marketplace-42",
        display_name="Без URL",
    )
    db_session.add(source)
    db_session.commit()

    outcome = sync_module.sync_source(db_session, project_id=project.id, source=source)

    assert outcome.ok is False
    assert outcome.error == "у источника нет base_url"


def test_archived_sources_are_skipped(db_session: Session, monkeypatch) -> None:
    """Архивный источник не опрашивается: иначе снятая с учёта площадка продолжала бы шуметь."""
    calls: list[str] = []

    def fake_sync_source(db, *, project_id, source):
        calls.append(source.display_name)
        return SourceOutcome(
            source_id=source.id,
            source_title=source.display_name,
            source_role="competitor",
            ok=True,
        )

    monkeypatch.setattr(sync_module, "sync_source", fake_sync_source)
    project, sources = _project_with_sources(db_session, count=2)
    sources_repo.update_source(db_session, sources[1], changes={"status": "archived"})

    sync_project(db_session, project_id=project.id)

    assert calls == ["Источник 0"]


def test_sync_api_returns_structure(client: TestClient, db_session: Session, monkeypatch) -> None:
    """POST /sync отдаёт итог по каждому источнику и признак частичного отказа."""
    project_id = client.post("/api/v1/projects", json={"name": "API"}).json()["id"]
    for index in range(2):
        client.post(
            f"/api/v1/projects/{project_id}/sources/competitors",
            json={"display_name": f"К{index}", "base_url": f"https://k{index}.example"},
        )

    def fake_sync_source(db, *, project_id, source):
        return SourceOutcome(
            source_id=source.id,
            source_title=source.display_name,
            source_role="competitor",
            ok=source.display_name == "К0",
            listings_created=1 if source.display_name == "К0" else 0,
            error=None if source.display_name == "К0" else "HTTP 503",
        )

    monkeypatch.setattr(sync_module, "sync_source", fake_sync_source)

    response = client.post(f"/api/v1/projects/{project_id}/sync")

    assert response.status_code == 200
    body = response.json()
    assert body["failed_sources"] == 1
    assert body["total_listings"] == 1
    assert [item["ok"] for item in body["outcomes"]] == [True, False]
    assert body["outcomes"][1]["error"] == "HTTP 503"


def test_sync_api_is_404_for_unknown_project(client: TestClient) -> None:
    response = client.post(f"/api/v1/projects/{uuid.uuid4()}/sync")

    assert response.status_code == 404


def test_source_health_reports_counters(client: TestClient, db_session: Session) -> None:
    """Мониторинг: число карточек по источнику и пустое состояние последней ошибки."""
    project_id = client.post("/api/v1/projects", json={"name": "Здоровье"}).json()["id"]
    source = client.post(
        f"/api/v1/projects/{project_id}/sources/competitors",
        json={
            "display_name": "Артель",
            "base_url": "https://artel.example",
            "path_scope": "catalog",
        },
    ).json()

    from decimal import Decimal

    from app.crawling.extractors.models import ExtractedProduct
    from app.storage.models.enums import AvailabilityStatus, ExtractionMethod

    listing, _ = catalog_repo.upsert_listing(
        db_session,
        source_id=uuid.UUID(source["id"]),
        product=ExtractedProduct(
            title="Фотоальбом",
            product_url="https://artel.example/catalog/a4.html",
            price=Decimal("12900"),
            currency="RUB",
            availability=AvailabilityStatus.IN_STOCK,
            method=ExtractionMethod.JSON_LD,
        ),
    )
    assert listing.id is not None

    response = client.get(f"/api/v1/projects/{project_id}/source-health")

    assert response.status_code == 200
    (row,) = response.json()
    assert row["listings"] == 1
    assert row["path_scope"] == "/catalog"
    assert row["last_job_status"] is None
    assert row["last_error"] is None
