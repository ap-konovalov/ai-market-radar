"""API сопоставления: очередь пар, решение, сохранение и влияние на Price Index."""

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.crawling.extractors.models import ExtractedProduct
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod
from app.storage.repositories import catalog as catalog_repo

RC2 = {
    "product_type": "photo_album",
    "format": "A4",
    "cover_material": "natural_leather",
    "volume_pages": 80,
    "personalization": "none",
}


def _project_with_pair(client: TestClient, db_session: Session) -> tuple[str, str, str]:
    """Проект, свой магазин и конкурент с одинаковой конфигурацией RC-2."""
    project_id = client.post("/api/v1/projects", json={"name": "Матчинг"}).json()["id"]
    own = client.post(
        f"/api/v1/projects/{project_id}/sources/store",
        json={"display_name": "Свой", "base_url": "http://own.example"},
    ).json()
    rival = client.post(
        f"/api/v1/projects/{project_id}/sources/competitors",
        json={"display_name": "Конкурент", "base_url": "http://rival.example"},
    ).json()
    for source, price in ((own, "18900.00"), (rival, "17500.00")):
        listing, _ = catalog_repo.upsert_listing(
            db_session,
            source_id=uuid.UUID(source["id"]),
            product=ExtractedProduct(
                title="Фотоальбом А4, 80 страниц",
                product_url=f"{source['base_url']}/a4-80",
                price=Decimal(price),
                currency="RUB",
                availability=AvailabilityStatus.MADE_TO_ORDER,
                method=ExtractionMethod.JSON_LD,
                sku="a4-80",
                config_attributes=RC2,
            ),
        )
        catalog_repo.add_offer_snapshot(
            db_session,
            listing=listing,
            price=Decimal(price),
            currency="RUB",
            availability=AvailabilityStatus.MADE_TO_ORDER,
            production_time_days=None,
            source_url=listing.product_url,
        )
    return project_id, own["id"], rival["id"]


def test_run_matching_creates_suggested_pair(client: TestClient, db_session: Session) -> None:
    """Прогон матчинга по собранным данным создаёт пару comparable в статусе suggested."""
    project_id, _, _ = _project_with_pair(client, db_session)

    response = client.post(f"/api/v1/projects/{project_id}/matches/run")

    assert response.status_code == 200
    body = response.json()
    assert body["comparable_groups"] == 1
    assert body["suggested"] == 1


def test_list_matches_filters(client: TestClient, db_session: Session) -> None:
    """Очередь отдаёт пару, фильтры по отношению и статусу работают."""
    project_id, _, _ = _project_with_pair(client, db_session)
    client.post(f"/api/v1/projects/{project_id}/matches/run")

    response = client.get(
        f"/api/v1/projects/{project_id}/matches", params={"relation": "comparable"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["by_relation"] == {"comparable": 1}
    item = body["items"][0]
    assert item["relation"] == "comparable"
    assert item["status"] == "suggested"
    assert item["listing_a_role"] in {"own", "competitor"}


def test_confirm_match_links_product_and_unlocks_index(
    client: TestClient, db_session: Session
) -> None:
    """Подтверждение связывает карточки и делает товар пригодным для Price Index."""
    project_id, _, _ = _project_with_pair(client, db_session)
    client.post(f"/api/v1/projects/{project_id}/matches/run")
    match_id = client.get(f"/api/v1/projects/{project_id}/matches").json()["items"][0][
        "match_id"
    ]

    before = client.get(f"/api/v1/projects/{project_id}/analytics/benchmark").json()
    assert before["summary"]["compared"] == 0

    response = client.post(
        f"/api/v1/projects/{project_id}/matches/{match_id}/decision",
        json={"status": "confirmed", "reviewed_by": "tester"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "confirmed"
    assert response.json()["product_id"] is not None

    after = client.get(f"/api/v1/projects/{project_id}/analytics/benchmark").json()
    assert after["summary"]["compared"] == 1
    assert after["price"][0]["index"] == 108.0


def test_rejected_match_is_not_reasked(client: TestClient, db_session: Session) -> None:
    """Отклонённая пара сохраняется и при повторном прогоне не переспрашивается."""
    project_id, _, _ = _project_with_pair(client, db_session)
    client.post(f"/api/v1/projects/{project_id}/matches/run")
    match_id = client.get(f"/api/v1/projects/{project_id}/matches").json()["items"][0][
        "match_id"
    ]
    client.post(
        f"/api/v1/projects/{project_id}/matches/{match_id}/decision",
        json={"status": "rejected"},
    )

    run = client.post(f"/api/v1/projects/{project_id}/matches/run").json()

    assert run["skipped_reviewed"] == 1
    listing = client.get(f"/api/v1/projects/{project_id}/matches").json()["items"][0]
    assert listing["status"] == "rejected"


def test_decision_validation(client: TestClient, db_session: Session) -> None:
    """Нельзя передать решение, кроме confirmed/rejected."""
    project_id, _, _ = _project_with_pair(client, db_session)
    client.post(f"/api/v1/projects/{project_id}/matches/run")
    match_id = client.get(f"/api/v1/projects/{project_id}/matches").json()["items"][0][
        "match_id"
    ]

    response = client.post(
        f"/api/v1/projects/{project_id}/matches/{match_id}/decision",
        json={"status": "suggested"},
    )

    assert response.status_code == 422


def test_matches_404_for_unknown_project(client: TestClient) -> None:
    response = client.get(f"/api/v1/projects/{uuid.uuid4()}/matches")

    assert response.status_code == 404
