"""API каталога: структура ответа, фильтры, изоляция проектов и крайние значения limit."""

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.crawling.extractors.models import ExtractedProduct
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod, PriceType
from app.storage.repositories import catalog as catalog_repo


def _project(client: TestClient, name: str = "Демо-мастерская") -> str:
    response = client.post("/api/v1/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def _source(
    client: TestClient,
    project_id: str,
    *,
    competitor: bool = False,
    url: str | None = None,
) -> str:
    route = "competitors" if competitor else "store"
    response = client.post(
        f"/api/v1/projects/{project_id}/sources/{route}",
        json={
            "display_name": "Конкурент" if competitor else "Свой магазин",
            "base_url": url or f"https://{'competitor' if competitor else 'shop'}.example",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def _card(
    title: str,
    *,
    url: str,
    method: ExtractionMethod = ExtractionMethod.JSON_LD,
    sku: str | None = None,
    price: str | None = "12900.00",
) -> ExtractedProduct:
    return ExtractedProduct(
        title=title,
        product_url=url,
        price=Decimal(price) if price is not None else None,
        currency="RUB" if price is not None else None,
        availability=AvailabilityStatus.IN_STOCK,
        method=method,
        price_type=PriceType.REGULAR if price is not None else PriceType.UNKNOWN,
        sku=sku,
        images=[f"{url}.jpg"],
        field_sources={"title": "name", "price": "offers.price"},
    )


def _seed(db_session: Session, source_id: str, cards: list[ExtractedProduct]) -> None:
    for card in cards:
        listing, _ = catalog_repo.upsert_listing(
            db_session, source_id=uuid.UUID(source_id), product=card
        )
        catalog_repo.add_offer_snapshot(
            db_session,
            listing=listing,
            price=card.price,
            currency=card.currency,
            availability=card.availability,
            production_time_days=None,
            source_url=card.product_url,
            price_type=card.price_type,
            raw_price_text=card.price_text,
        )


def test_catalog_returns_structure_with_counters(
    client: TestClient, db_session: Session
) -> None:
    """200 и полная структура: карточка, счётчики по способу и по источнику."""
    project_id = _project(client)
    source_id = _source(client, project_id)
    _seed(db_session, source_id, [_card("Фотоальбом", url="http://shop.example/a4", sku="A4")])

    response = client.get(f"/api/v1/projects/{project_id}/catalog")

    assert response.status_code == 200
    body = response.json()
    assert body["project_id"] == project_id
    assert body["total"] == 1
    assert body["by_method"] == {"json_ld": 1}
    assert body["by_source"] == {"Свой магазин": 1}
    (item,) = body["items"]
    assert item["title"] == "Фотоальбом"
    assert item["method"] == "json_ld"
    assert item["source_role"] == "own"
    assert item["price"] == "12900.00"
    assert item["currency"] == "RUB"
    assert item["price_type"] == "regular"
    assert item["availability"] == "in_stock"
    assert item["confidence"] == 1.0
    assert item["field_sources"] == {"title": "name", "price": "offers.price"}
    assert item["image"] == "http://shop.example/a4.jpg"


def test_catalog_is_filtered_by_source(client: TestClient, db_session: Session) -> None:
    """Фильтр source_id оставляет карточки одного источника."""
    project_id = _project(client)
    own = _source(client, project_id)
    rival = _source(client, project_id, competitor=True)
    _seed(db_session, own, [_card(f"Свой {i}", url=f"http://shop/{i}") for i in range(3)])
    _seed(db_session, rival, [_card(f"Чужой {i}", url=f"http://rival/{i}") for i in range(2)])

    response = client.get(
        f"/api/v1/projects/{project_id}/catalog", params={"source_id": rival}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["by_source"] == {"Конкурент": 2}
    assert {item["source_id"] for item in body["items"]} == {rival}


def test_catalog_is_filtered_by_method(client: TestClient, db_session: Session) -> None:
    """Фильтр method отдаёт только карточки указанного способа, пустой результат — не 404."""
    project_id = _project(client)
    source_id = _source(client, project_id)
    _seed(
        db_session,
        source_id,
        [
            _card("JSON-LD", url="http://shop.example/1"),
            _card("Microdata", url="http://shop.example/2", method=ExtractionMethod.MICRODATA),
        ],
    )

    microdata = client.get(
        f"/api/v1/projects/{project_id}/catalog", params={"method": "microdata"}
    )
    html = client.get(f"/api/v1/projects/{project_id}/catalog", params={"method": "html"})

    assert microdata.status_code == 200
    assert microdata.json()["total"] == 1
    assert microdata.json()["items"][0]["title"] == "Microdata"
    assert html.status_code == 200
    assert html.json()["total"] == 0
    assert html.json()["items"] == []


def test_catalog_of_foreign_project_is_404(client: TestClient) -> None:
    """Проект, которого нет, не отдаёт каталог даже пустой."""
    response = client.get(f"/api/v1/projects/{uuid.uuid4()}/catalog")

    assert response.status_code == 404


def test_source_of_another_project_is_404(client: TestClient, db_session: Session) -> None:
    """Источник чужого проекта нельзя подставить в фильтр: утечки между проектами нет."""
    first = _project(client, "Первый")
    second = _project(client, "Второй")
    foreign_source = _source(client, first)
    _seed(db_session, foreign_source, [_card("Чужой", url="http://shop.example/x")])

    response = client.get(
        f"/api/v1/projects/{second}/catalog", params={"source_id": foreign_source}
    )

    assert response.status_code == 404
    assert client.get(f"/api/v1/projects/{second}/catalog").json()["total"] == 0


def test_limit_zero_is_422(client: TestClient) -> None:
    """limit=0 бессмысленен: Pydantic отклоняет запрос до обращения к базе."""
    project_id = _project(client)

    assert client.get(f"/api/v1/projects/{project_id}/catalog?limit=0").status_code == 422


def test_limit_caps_the_answer(client: TestClient, db_session: Session) -> None:
    """limit меньше числа карточек обрезает ответ, но total считает по отданным."""
    project_id = _project(client)
    source_id = _source(client, project_id)
    _seed(
        db_session, source_id, [_card(f"Товар {i}", url=f"http://shop/{i}") for i in range(3)]
    )

    response = client.get(f"/api/v1/projects/{project_id}/catalog?limit=2")

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert len(response.json()["items"]) == 2


def test_catalog_sees_only_latest_snapshot(client: TestClient, db_session: Session) -> None:
    """В карточке — только последняя цена, а не история наблюдений."""
    project_id = _project(client)
    source_id = _source(client, project_id)
    album = _card("Фотоальбом", url="http://shop/a4", price="12900.00")
    cheaper = _card("Фотоальбом", url="http://shop/a4", price="11900.00")
    _seed(db_session, source_id, [album])
    _seed(db_session, source_id, [cheaper])

    body = client.get(f"/api/v1/projects/{project_id}/catalog").json()

    assert body["total"] == 1
    assert body["items"][0]["price"] == "11900.00"
