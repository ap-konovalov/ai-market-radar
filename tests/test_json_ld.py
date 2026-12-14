"""Разбор Schema.org JSON-LD: что берём, что отвергаем."""

from decimal import Decimal

from app.crawling.extractors.json_ld import extract_products
from app.storage.models.enums import AvailabilityStatus, PriceType


def _page(json_ld: str) -> str:
    return f'<html><head><script type="application/ld+json">{json_ld}</script></head></html>'


def test_extracts_product_with_offer() -> None:
    """Обычная карточка: название, цена, наличие, срок изготовления."""
    html = _page(
        '{"@type":"Product","name":"Фотоальбом","gtin13":"4601234567890",'
        '"brand":{"@type":"Brand","name":"Кожа"},'
        '"offers":{"@type":"Offer","price":"12900.00","priceCurrency":"RUB",'
        '"availability":"https://schema.org/InStock"},'
        '"additionalProperty":[{"name":"Срок изготовления, дней","value":7}]}'
    )

    (product,) = extract_products(html, "http://example/p/1")

    assert product.title == "Фотоальбом"
    assert product.price == Decimal("12900.00")
    assert product.currency == "RUB"
    assert product.availability is AvailabilityStatus.IN_STOCK
    assert product.gtin == "4601234567890"
    assert product.brand == "Кожа"
    assert product.production_time_days == 7


def test_product_inside_graph_is_found() -> None:
    """@graph — обёртка Schema.org; Product внутри неё должен извлекаться."""
    html = _page(
        '{"@context":"https://schema.org","@graph":['
        '{"@type":"BreadcrumbList"},'
        '{"@type":"Product","name":"Папка","offers":{"@type":"Offer","price":"4900"}}]}'
    )

    products = extract_products(html, "http://example/p/2")

    assert [item.title for item in products] == ["Папка"]


def test_aggregate_offer_is_kept_as_from_price() -> None:
    """«Цена от…» сохраняется как price_type=from: карточка видна, но в индекс не идёт."""
    html = _page(
        '{"@type":"Product","name":"Книга","offers":{"@type":"AggregateOffer","lowPrice":"1000"}}'
    )

    (product,) = extract_products(html, "http://example/p/3")

    assert product.price == Decimal("1000")
    assert product.price_type is PriceType.FROM
    assert product.notes


def test_broken_json_is_ignored() -> None:
    """Битый JSON-блок не роняет обход: страница просто даёт пустой список."""
    assert extract_products(_page('{"@type":"Product",'), "http://example/p/4") == []


def test_no_structured_data() -> None:
    """Страница без разметки — пустой список, а не исключение."""
    assert extract_products("<html><body>нет разметки</body></html>", "http://x") == []


def test_price_with_spaces_and_comma() -> None:
    """Цена «12 900,00» приводится к Decimal; неразрывный пробел тоже чистится."""
    html = _page(
        '{"@type":"Product","name":"Рамка",'
        '"offers":{"@type":"Offer","price":"12\u00a0900,00","priceCurrency":"RUB"}}'
    )

    (product,) = extract_products(html, "http://example/p/5")

    assert product.price == Decimal("12900.00")


def test_product_group_without_own_offers_uses_variant_offers() -> None:
    """У ProductGroup цены бывают только в вариантах: группа не должна пропадать целиком."""
    html = _page(
        '{"@type":"ProductGroup","name":"Фотоальбом","hasVariant":['
        '{"@type":"Product","name":"Фотоальбом чёрный","sku":"A4-BLK",'
        '"offers":{"@type":"Offer","price":"12900","priceCurrency":"RUB"}},'
        '{"@type":"Product","name":"Фотоальбом белый","sku":"A4-WHT",'
        '"offers":{"@type":"Offer","price":"12900","priceCurrency":"RUB"}}]}'
    )

    cards = extract_products(html, "http://example/p/a4")

    assert [card.title for card in cards] == ["Фотоальбом чёрный", "Фотоальбом белый"]
    assert [card.sku for card in cards] == ["A4-BLK", "A4-WHT"]
    assert {card.price for card in cards} == {Decimal("12900")}
