"""Идемпотентность повторного скана: карточка опознаётся по внешнему id, а не плодится."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.crawling.extractors.models import ExtractedProduct
from app.storage.models import OfferSnapshot, ProductListing, Project, Source
from app.storage.models.enums import (
    AvailabilityStatus,
    ExtractionMethod,
    SourceType,
)
from app.storage.repositories import catalog as catalog_repo


def _source(db_session: Session) -> Source:
    project = Project(name="Мастерская")
    db_session.add(project)
    db_session.commit()
    source = Source(
        project_id=project.id,
        source_type=SourceType.OWN_STORE,
        base_url="http://shop.example",
        display_name="Свой магазин",
    )
    db_session.add(source)
    db_session.commit()
    return source


def _card(*, url: str, sku: str | None = None, price: str = "12900.00") -> ExtractedProduct:
    return ExtractedProduct(
        title="Фотоальбом А4",
        product_url=url,
        price=Decimal(price),
        currency="RUB",
        availability=AvailabilityStatus.IN_STOCK,
        method=ExtractionMethod.JSON_LD,
        sku=sku,
    )


def _count(db_session: Session, model: type) -> int:
    return db_session.scalar(select(func.count()).select_from(model)) or 0


def test_second_scan_updates_instead_of_creating(db_session: Session) -> None:
    """Два подряд upsert'а по sku: created=True, затем False, запись одна."""
    source = _source(db_session)
    card = _card(url="http://shop.example/p/a4", sku="A4-BLK")

    listing, created_first = catalog_repo.upsert_listing(
        db_session, source_id=source.id, product=card
    )
    _, created_second = catalog_repo.upsert_listing(db_session, source_id=source.id, product=card)

    assert created_first is True
    assert created_second is False
    assert _count(db_session, ProductListing) == 1
    assert listing.source_product_id == "A4-BLK"


def test_listing_without_sku_is_keyed_by_url(db_session: Session) -> None:
    """Без sku ключом становится адрес: NULL в UNIQUE не защищает от дублей."""
    source = _source(db_session)
    card = _card(url="http://shop.example/p/a4")

    _, created_first = catalog_repo.upsert_listing(db_session, source_id=source.id, product=card)
    listing, created_second = catalog_repo.upsert_listing(
        db_session, source_id=source.id, product=card
    )

    assert created_first is True
    assert created_second is False
    assert _count(db_session, ProductListing) == 1
    assert listing.source_product_id == "http://shop.example/p/a4"
    assert listing.sku is None


def test_changed_price_updates_the_same_listing(db_session: Session) -> None:
    """Новая цена — та же карточка, второй снимок, а не вторая карточка."""
    source = _source(db_session)
    first = _card(url="http://shop.example/p/a4", sku="A4")
    second = _card(url="http://shop.example/p/a4", sku="A4", price="11900.00")

    listing, _ = catalog_repo.upsert_listing(db_session, source_id=source.id, product=first)
    catalog_repo.add_offer_snapshot(
        db_session,
        listing=listing,
        price=first.price,
        currency=first.currency,
        availability=first.availability,
        production_time_days=None,
        source_url=first.product_url,
    )
    catalog_repo.upsert_listing(db_session, source_id=source.id, product=second)
    _, snapshot_created = catalog_repo.add_offer_snapshot(
        db_session,
        listing=listing,
        price=second.price,
        currency=second.currency,
        availability=second.availability,
        production_time_days=None,
        source_url=second.product_url,
    )

    assert snapshot_created is True
    assert _count(db_session, ProductListing) == 1
    assert _count(db_session, OfferSnapshot) == 2


def test_unchanged_price_does_not_add_a_snapshot(db_session: Session) -> None:
    """Повторный скан с той же ценой и наличием снимок не добавляет."""
    source = _source(db_session)
    card = _card(url="http://shop.example/p/a4", sku="A4")

    listing, _ = catalog_repo.upsert_listing(db_session, source_id=source.id, product=card)
    for _ in range(2):
        _, created = catalog_repo.add_offer_snapshot(
            db_session,
            listing=listing,
            price=card.price,
            currency=card.currency,
            availability=card.availability,
            production_time_days=None,
            source_url=card.product_url,
        )
    assert created is False
    assert _count(db_session, OfferSnapshot) == 1


def test_repeated_scan_refreshes_confirmation_time(db_session: Session) -> None:
    """Повтор сбор той же цены после истечения окна обновляет время подтверждения.

    Иначе проект после TTL навсегда становится «устаревшим»: новых снимков нет,
    а старый остаётся с прежней датой, и проверка качества данных блокирует анализ.
    """
    source = _source(db_session)
    card = _card(url="http://shop.example/p/a5", sku="A5")
    listing, _ = catalog_repo.upsert_listing(db_session, source_id=source.id, product=card)
    old = datetime.now(UTC) - timedelta(days=30)
    snapshot, _ = catalog_repo.add_offer_snapshot(
        db_session,
        listing=listing,
        price=card.price,
        currency=card.currency,
        availability=card.availability,
        production_time_days=None,
        source_url=card.product_url,
        observed_at=old,
    )

    fresh, created = catalog_repo.add_offer_snapshot(
        db_session,
        listing=listing,
        price=card.price,
        currency=card.currency,
        availability=card.availability,
        production_time_days=None,
        source_url=card.product_url,
    )

    assert created is False
    assert fresh.id == snapshot.id
    assert _count(db_session, OfferSnapshot) == 1
    confirmed = fresh.captured_at
    if confirmed.tzinfo is None:
        confirmed = confirmed.replace(tzinfo=UTC)
    assert confirmed > old + timedelta(days=1)


def test_sku_is_searched_before_url_for_legacy_rows(db_session: Session) -> None:
    """Старая запись, найденная по адресу, получает sku и больше не дублируется."""
    source = _source(db_session)
    legacy = _card(url="http://shop.example/p/a4")
    catalog_repo.upsert_listing(db_session, source_id=source.id, product=legacy)

    labelled = _card(url="http://shop.example/p/a4", sku="A4-BLK")
    listing, created = catalog_repo.upsert_listing(
        db_session, source_id=source.id, product=labelled
    )

    assert created is False
    assert _count(db_session, ProductListing) == 1
    assert listing.sku == "A4-BLK"
    assert listing.source_product_id == "A4-BLK"
    assert catalog_repo.find_listing(db_session, source_id=source.id, key="A4-BLK") is listing


def test_unknown_key_returns_none(db_session: Session) -> None:
    """Поиск несуществующей карточки — None, без исключения."""
    source = _source(db_session)

    assert (
        catalog_repo.find_listing(
            db_session, source_id=source.id, key="нет-такого"
        )
        is None
    )
    assert catalog_repo.find_listing(db_session, source_id=uuid.uuid4(), key="A4") is None
