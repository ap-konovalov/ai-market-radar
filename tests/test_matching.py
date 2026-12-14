"""Каскад сопоставления (, ) и сохранение решений пользователя."""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.matching import decide, match_project
from app.crawling.extractors.models import ExtractedProduct
from app.storage.models import Product, ProductListing, ProductMatch, Project, Source
from app.storage.models.enums import (
    AvailabilityStatus,
    ExtractionMethod,
    MatchRelation,
    MatchStatus,
    SourceType,
)
from app.storage.repositories import catalog as catalog_repo


def _project(db_session: Session) -> tuple[Project, Source, Source]:
    project = Project(name="Сопоставление")
    db_session.add(project)
    db_session.commit()
    own = Source(
        project_id=project.id,
        source_type=SourceType.OWN_STORE,
        base_url="http://own.example",
        display_name="Свой",
    )
    rival = Source(
        project_id=project.id,
        source_type=SourceType.COMPETITOR_WEBSITE,
        base_url="http://rival.example",
        display_name="Конкурент",
    )
    db_session.add_all([own, rival])
    db_session.commit()
    return project, own, rival


def _card(
    db_session: Session,
    source: Source,
    *,
    title: str,
    gtin: str | None = None,
    sku: str | None = None,
    config: dict | None = None,
    price: str = "100.00",
) -> ProductListing:
    listing, _ = catalog_repo.upsert_listing(
        db_session,
        source_id=source.id,
        product=ExtractedProduct(
            title=title,
            product_url=f"http://{source.display_name}.example/{sku or title}",
            price=Decimal(price),
            currency="RUB",
            availability=AvailabilityStatus.MADE_TO_ORDER,
            method=ExtractionMethod.JSON_LD,
            gtin=gtin,
            sku=sku,
            config_attributes=config or {},
        ),
    )
    return listing


def test_gtin_match_is_exact_and_confirmed(db_session: Session) -> None:
    """Одинаковый валидный GTIN — exact, подтверждается сам."""
    project, own, rival = _project(db_session)
    a = _card(db_session, own, title="Альбом А4", gtin="4601234567893", sku="g")
    b = _card(db_session, rival, title="Альбом А4", gtin="4601234567893", sku="g")

    summary = match_project(db_session, project_id=project.id)

    match = db_session.scalar(select(ProductMatch))
    assert match.relation is MatchRelation.EXACT
    assert match.status is MatchStatus.CONFIRMED
    assert a.product_id == b.product_id is not None
    assert summary.exact_groups == 1


def test_invalid_gtin_is_not_used(db_session: Session) -> None:
    """GTIN с ошибкой контрольной суммы не связывает товары."""
    project, own, rival = _project(db_session)
    _card(db_session, own, title="Альбом", gtin="4601234567890", sku="a")
    _card(db_session, rival, title="Альбом", gtin="4601234567890", sku="b")

    match_project(db_session, project_id=project.id)

    assert db_session.scalar(select(ProductMatch)) is None


def test_comparable_by_reference_config(db_session: Session) -> None:
    """Одинаковая эталонная конфигурация → comparable, но НЕ подтверждается автоматически."""
    project, own, rival = _project(db_session)
    config = {
        "product_type": "photo_album",
        "format": "A4",
        "cover_material": "natural_leather",
        "volume_pages": 80,
        "personalization": "none",
    }
    _card(db_session, own, title="Фотоальбом А4, 80 стр.", config=config, sku="rc2o")
    _card(db_session, rival, title="Фотоальбом А4, 80 стр.", config=config, sku="rc2r")

    match_project(db_session, project_id=project.id)

    match = db_session.scalar(select(ProductMatch))
    assert match.relation is MatchRelation.COMPARABLE
    assert match.status is MatchStatus.SUGGESTED


def test_similar_volumes_are_not_exact(db_session: Session) -> None:
    """40 и 80 страниц при одинаковом формате — similar, не comparable и не exact."""
    project, own, rival = _project(db_session)
    base = {
        "product_type": "photo_album",
        "format": "A4",
        "cover_material": "natural_leather",
        "personalization": "none",
    }
    _card(db_session, own, title="Фотоальбом А4", config={**base, "volume_pages": 40}, sku="s40")
    _card(db_session, rival, title="Фотоальбом А4", config={**base, "volume_pages": 80}, sku="s80")

    match_project(db_session, project_id=project.id)

    match = db_session.scalar(select(ProductMatch))
    assert match.relation is MatchRelation.SIMILAR


def test_different_product_types_are_not_matched(db_session: Session) -> None:
    """Рамка и альбом — не пара, даже при разной комплектации."""
    project, own, rival = _project(db_session)
    _card(db_session, own, title="Фоторамка 10×15", sku="f1")
    _card(db_session, rival, title="Фотоальбом А4", sku="a1")

    match_project(db_session, project_id=project.id)

    assert db_session.scalar(select(ProductMatch)) is None


def test_decision_is_not_reasked_without_changes(db_session: Session) -> None:
    """Подтверждённая пара при повторном прогоне и тех же данных не переспрашивается."""
    project, own, rival = _project(db_session)
    config = {
        "product_type": "photo_album",
        "format": "A4",
        "cover_material": "natural_leather",
        "volume_pages": 80,
        "personalization": "none",
    }
    _card(db_session, own, title="Альбом", config=config, sku="o")
    _card(db_session, rival, title="Альбом", config=config, sku="r")
    match_project(db_session, project_id=project.id)

    match = db_session.scalar(select(ProductMatch))
    match.status = MatchStatus.CONFIRMED
    db_session.commit()

    summary = match_project(db_session, project_id=project.id)

    assert summary.skipped_reviewed == 1
    db_session.refresh(match)
    assert match.status is MatchStatus.CONFIRMED


def test_competitor_to_competitor_is_matched(db_session: Session) -> None:
    """Пара «конкурент ↔ конкурент» тоже находится — иначе не посчитать ассортиментный gap."""
    project, _own, rival = _project(db_session)
    second = Source(
        project_id=project.id,
        source_type=SourceType.COMPETITOR_WEBSITE,
        base_url="http://rival2.example",
        display_name="Конкурент 2",
    )
    db_session.add(second)
    db_session.commit()
    config = {
        "product_type": "photo_album",
        "format": "A4",
        "cover_material": "natural_leather",
        "volume_pages": 80,
        "personalization": "none",
    }
    _card(db_session, rival, title="Альбом", config=config, sku="a")
    _card(db_session, second, title="Альбом", config=config, sku="b")

    match_project(db_session, project_id=project.id)

    match = db_session.scalar(select(ProductMatch))
    assert match is not None
    assert match.relation is MatchRelation.COMPARABLE


def test_decide_returns_exact_for_gtin() -> None:
    """Прямой вызов каскада: GTIN важнее характеристик."""
    from app.catalog.matching import ListingProfile
    from app.catalog.normalization import ConfigKeys

    keys = ConfigKeys("photo_album", "A4", "natural_leather", 40, "none")
    a = ListingProfile(
        uuid.uuid4(), uuid.uuid4(), "A", "a", "b1", "4601234567893", None, None, keys, None
    )
    b = ListingProfile(
        uuid.uuid4(), uuid.uuid4(), "B", "b", "b2", "4601234567893", None, None, keys, None
    )
    decision = decide(a, b)
    assert decision is not None
    assert decision.relation is MatchRelation.EXACT


def test_match_creates_single_product_per_group(db_session: Session) -> None:
    """Две карточки одного GTIN дают один Product, а не два."""
    project, own, rival = _project(db_session)
    _card(db_session, own, title="Альбом", gtin="4601234567893", sku="a")
    _card(db_session, rival, title="Альбом", gtin="4601234567893", sku="b")

    match_project(db_session, project_id=project.id)

    products = list(db_session.scalars(select(Product)))
    assert len(products) == 1
