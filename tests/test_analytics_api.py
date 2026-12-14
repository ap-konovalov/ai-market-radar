"""API аналитики: benchmark report, история карточки, отказы и подписи."""

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.crawling.extractors.models import ExtractedProduct
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod
from app.storage.repositories import catalog as catalog_repo

RC1 = {
    "product_type": "photo_album",
    "format": "A4",
    "cover_material": "natural_leather",
    "volume_pages": 40,
    "personalization": "none",
}
RC2 = {
    "product_type": "photo_album",
    "format": "A4",
    "cover_material": "natural_leather",
    "volume_pages": 80,
    "personalization": "none",
}
RC5 = {
    "product_type": "coin_album",
    "format": "optima",
    "cover_material": "natural_leather",
    "personalization": "name_or_monogram",
}


def _project(client: TestClient) -> str:
    return client.post("/api/v1/projects", json={"name": "Аналитика"}).json()["id"]


def _source(client: TestClient, project_id: str, path: str, name: str, url: str) -> dict:
    return client.post(
        f"/api/v1/projects/{project_id}/sources/{path}",
        json={"display_name": name, "base_url": url},
    ).json()


def _listing(
    db_session: Session,
    *,
    source_id: str,
    title: str,
    price: str,
    config: dict,
    slug: str,
    gtin: str | None = None,
) -> None:
    listing, _ = catalog_repo.upsert_listing(
        db_session,
        source_id=uuid.UUID(source_id),
        product=ExtractedProduct(
            title=title,
            product_url=f"http://src.example/{slug}",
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
        db_session,
        listing=listing,
        price=Decimal(price),
        currency="RUB",
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=7,
        source_url=listing.product_url,
    )


def _project_with_prices(client: TestClient, db_session: Session) -> str:
    """Проект: свой магазин, два конкурента, exact-группа, comparable-пара и разрыв."""
    project_id = _project(client)
    own = _source(client, project_id, "store", "Свой", "http://own.example")
    rival = _source(client, project_id, "competitors", "Артель", "http://rival.example")
    rival2 = _source(client, project_id, "competitors", "Вереск", "http://rival2.example")

    _listing(
        db_session, source_id=own["id"], title="Альбом А4 40, кожа", price="12900.00",
        config=RC1, slug="own-rc1", gtin="4601234567893",
    )
    _listing(
        db_session, source_id=rival["id"], title="Фотоальбом А4 40, кожа", price="11900.00",
        config=RC1, slug="rival-rc1", gtin="4601234567893",
    )
    _listing(
        db_session, source_id=rival2["id"], title="Фотоальбом А4 40, гладкая кожа",
        price="14200.00", config=RC1, slug="rival2-rc1", gtin="4601234567893",
    )

    # Свой и конкурент без GTIN, но с одной эталонной конфигурацией RC-2 → comparable.
    _listing(
        db_session, source_id=own["id"], title="Альбом А4 80, кожа", price="18900.00",
        config=RC2, slug="own-rc2",
    )
    _listing(
        db_session, source_id=rival["id"], title="Фотоальбом А4 80, кожа", price="17500.00",
        config=RC2, slug="rival-rc2",
    )

    # Товар только у конкурентов: разрыв ассортимента.
    _listing(
        db_session, source_id=rival["id"], title="Папка для монет «Оптима»", price="4550.00",
        config=RC5, slug="rival-rc5",
    )
    _listing(
        db_session, source_id=rival2["id"], title="Альбом для монет «Оптима»", price="4700.00",
        config=RC5, slug="rival2-rc5",
    )
    client.post(f"/api/v1/projects/{project_id}/matches/run")
    return project_id


def test_benchmark_has_price_min_median_max(client: TestClient, db_session: Session) -> None:
    """Benchmark: медиана, min и max конкурентов и индекс по GTIN-товару."""
    project_id = _project_with_prices(client, db_session)

    body = client.get(f"/api/v1/projects/{project_id}/analytics/benchmark").json()

    assert body["summary"]["compared"] >= 1
    metric = next(item for item in body["price"] if item["title"].startswith("Альбом А4"))
    assert metric["median_competitor_price"] == "13050.00"
    assert metric["min_competitor_price"] == "11900.00"
    assert metric["max_competitor_price"] == "14200.00"
    assert metric["index"] == 98.85
    assert metric["position"] == "at_median"


def test_benchmark_labels_comparable(client: TestClient, db_session: Session) -> None:
    """Comparable-индекс подписан «сопоставимых конфигураций» и приводит сроки."""
    project_id = _project_with_prices(client, db_session)
    ids = client.get(f"/api/v1/projects/{project_id}/matches", params={"relation": "comparable"})
    for item in ids.json()["items"]:
        client.post(
            f"/api/v1/projects/{project_id}/matches/{item['match_id']}/decision",
            json={"status": "confirmed"},
        )

    body = client.get(f"/api/v1/projects/{project_id}/analytics/benchmark").json()

    comparable = [item for item in body["price"] if item["relation"] == "comparable"]
    assert comparable
    for item in comparable:
        assert "сопоставимых конфигураций" in item["relation_note"]


def test_benchmark_explains_skipped_with_codes(client: TestClient, db_session: Session) -> None:
    """Товары без пары попадают в skipped с кодом причины, а не исчезают."""
    project_id = _project_with_problem(client, db_session)

    body = client.get(f"/api/v1/projects/{project_id}/analytics/benchmark").json()

    codes = {item["reason_code"] for item in body["skipped"]}
    assert "no_pair" in codes
    for item in body["skipped"]:
        assert item["reason"]


def _project_with_problem(client: TestClient, db_session: Session) -> str:
    """Свой товар без конкурента: в индекс не идёт, но причина должна быть видна."""
    project_id = _project(client)
    own = _source(client, project_id, "store", "Свой", "http://own.example")
    _listing(
        db_session, source_id=own["id"], title="Фоторамка 10x15", price="3400.00",
        config={"product_type": "photo_frame", "format": "10x15"}, slug="own-frame",
    )
    return project_id


def test_benchmark_coverage_and_assortment(client: TestClient, db_session: Session) -> None:
    """Coverage считает долю покрытых своих товаров, assortment — разрыв с оговоркой."""
    project_id = _project_with_prices(client, db_session)

    body = client.get(f"/api/v1/projects/{project_id}/analytics/benchmark").json()

    assert body["coverage"]["own_total"] >= 1
    assert 0 <= body["coverage"]["rate"] <= 100
    assert "не доказанная рыночная возможность" in body["assortment"]["caveat"]
    assert any(item["key"] == "coin_album" for item in body["assortment"]["categories"])


def test_benchmark_history_tracks_price_change(
    client: TestClient, db_session: Session
) -> None:
    """История цен: второй снимок с другой ценой даёт изменение в отчёте."""
    project_id = _project_with_problem(client, db_session)
    listing_id = client.get(
        f"/api/v1/projects/{project_id}/catalog"
    ).json()["items"][0]["listing_id"]

    from app.storage.models import ProductListing

    listing = db_session.get(ProductListing, uuid.UUID(listing_id))
    catalog_repo.add_offer_snapshot(
        db_session,
        listing=listing,
        price=Decimal("3900.00"),
        currency="RUB",
        availability=AvailabilityStatus.MADE_TO_ORDER,
        production_time_days=5,
        source_url=listing.product_url,
    )

    body = client.get(f"/api/v1/projects/{project_id}/analytics/benchmark").json()

    changed = [item for item in body["history"] if item["listing_id"] == listing_id]
    assert changed
    assert changed[0]["changed"] is True
    assert Decimal(changed[0]["net_change"]) == Decimal("500.00")


def test_listing_history_endpoint(client: TestClient, db_session: Session) -> None:
    """История одной карточки по listing_id; чужой id — 404."""
    project_id = _project_with_problem(client, db_session)
    listing_id = client.get(
        f"/api/v1/projects/{project_id}/catalog"
    ).json()["items"][0]["listing_id"]

    response = client.get(
        f"/api/v1/projects/{project_id}/analytics/offers/{listing_id}/history"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["history"]["listing_id"] == listing_id
    assert body["history"]["latest_offer"]["source_url"]
    assert (
        client.get(
            f"/api/v1/projects/{project_id}/analytics/offers/{uuid.uuid4()}/history"
        ).status_code
        == 404
    )


def test_benchmark_404_for_unknown_project(client: TestClient) -> None:
    response = client.get(f"/api/v1/projects/{uuid.uuid4()}/analytics/benchmark")

    assert response.status_code == 404


def test_benchmark_does_not_mix_variants(client: TestClient, db_session: Session) -> None:
    """RC-1 и RC-2 не смешиваются: 40 и 80 страниц — разные товары."""
    project_id = _project(client)
    own = _source(client, project_id, "store", "Свой", "http://own.example")
    rival = _source(client, project_id, "competitors", "Артель", "http://rival.example")
    _listing(
        db_session, source_id=own["id"], title="Альбом А4, 40 страниц", price="12900.00",
        config=RC1, slug="own-40",
    )
    _listing(
        db_session, source_id=rival["id"], title="Альбом А4, 80 страниц", price="17500.00",
        config=RC2, slug="rival-80",
    )

    body = client.get(f"/api/v1/projects/{project_id}/analytics/benchmark").json()

    assert body["price"] == []
    codes = {item["reason_code"] for item in body["skipped"]}
    assert "no_pair" in codes
