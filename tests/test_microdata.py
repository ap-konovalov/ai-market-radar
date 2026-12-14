"""Разбор Schema.org Microdata: itemscope/itemtype/itemprop и вложенные item'ы."""

from decimal import Decimal

from app.crawling.extractors.microdata import extract_products
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod, PriceType


def _page(body: str) -> str:
    """Microdata живёт в теле документа, в отличие от JSON-LD в head."""
    return f"<html><body>{body}</body></html>"


def test_product_with_nested_offer() -> None:
    """Offer вложен в Product через itemprop: цена берётся из item'а Offer."""
    html = _page(
        """
        <div itemscope itemtype="https://schema.org/Product">
          <h1 itemprop="name">Фотоальбом А4</h1>
          <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
            <meta itemprop="price" content="12900.00">
            <meta itemprop="priceCurrency" content="RUB">
            <link itemprop="availability" href="https://schema.org/InStock">
          </div>
        </div>
        """
    )

    (card,) = extract_products(html, "http://shop.local/catalog/a4.html")

    assert card.title == "Фотоальбом А4"
    assert card.price == Decimal("12900.00")
    assert card.currency == "RUB"
    assert card.availability is AvailabilityStatus.IN_STOCK
    assert card.method is ExtractionMethod.MICRODATA
    assert card.product_url == "http://shop.local/catalog/a4.html"


def test_text_property_is_collapsed() -> None:
    """Текст с переносами и лишними пробелами склеивается в одну строку."""
    html = _page(
        """
        <div itemscope itemtype="https://schema.org/Product">
          <h2 itemprop="name">
              Фоторамка
              10×15
          </h2>
          <span itemprop="offers" itemscope itemtype="https://schema.org/Offer">
            <span itemprop="price">3 400 ₽</span>
          </span>
        </div>
        """
    )

    (card,) = extract_products(html, "http://shop.local/p/frame")

    assert card.title == "Фоторамка 10×15"
    assert card.price == Decimal("3400")
    assert card.currency == "RUB"
    assert card.price_text == "3 400 ₽"


def test_brand_as_nested_item() -> None:
    """brand объявлен вложенным item'ом Brand: его name не затирает имя товара."""
    html = _page(
        """
        <div itemscope itemtype="https://schema.org/Product">
          <span itemprop="name">Папка для монет</span>
          <div itemprop="brand" itemscope itemtype="https://schema.org/Brand">
            <span itemprop="name">Кожа и буквы</span>
          </div>
          <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
            <meta itemprop="price" content="4900">
            <meta itemprop="priceCurrency" content="RUB">
          </div>
        </div>
        """
    )

    (card,) = extract_products(html, "http://shop.local/p/coins")

    assert card.title == "Папка для монет"
    assert card.brand == "Кожа и буквы"


def test_availability_by_schema_suffix() -> None:
    """Наличие понимается по хвосту URL: MadeToOrder → made_to_order."""
    html = _page(
        """
        <div itemscope itemtype="https://schema.org/Product">
          <span itemprop="name">Футляр</span>
          <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
            <meta itemprop="price" content="8900">
            <meta itemprop="priceCurrency" content="RUB">
            <link itemprop="availability" href="https://schema.org/MadeToOrder">
          </div>
        </div>
        """
    )

    (card,) = extract_products(html, "http://shop.local/p/case")

    assert card.availability is AvailabilityStatus.MADE_TO_ORDER


def test_no_microdata_returns_empty() -> None:
    """Страница без itemscope — пустой список, а не исключение."""
    assert extract_products("<html><body><h1>О нас</h1></body></html>", "http://x") == []


def test_product_without_offer_is_skipped() -> None:
    """Product без offers карточкой не считается: продавать нечего."""
    html = _page(
        """
        <div itemscope itemtype="https://schema.org/Product">
          <span itemprop="name">Витрина</span>
        </div>
        """
    )

    assert extract_products(html, "http://x/p/1") == []


def test_price_type_from_aggregate_offer() -> None:
    """AggregateOffer → price_type=from: карточка видна, но в индекс не идёт."""
    html = _page(
        """
        <div itemscope itemtype="https://schema.org/Product">
          <span itemprop="name">Книга</span>
          <div itemprop="offers" itemscope itemtype="https://schema.org/AggregateOffer">
            <meta itemprop="lowPrice" content="1000">
            <meta itemprop="priceCurrency" content="RUB">
          </div>
        </div>
        """
    )

    (card,) = extract_products(html, "http://shop.local/p/book")

    assert card.price == Decimal("1000")
    assert card.price_type is PriceType.FROM
    assert card.notes


def test_malformed_html_does_not_crash() -> None:
    """Лишние закрывающие теги не сносят стек: карточка всё равно собирается."""
    html = _page(
        """
        </div></span>
        <div itemscope itemtype="https://schema.org/Product">
          <span itemprop="name">Рамка</span>
          <span itemprop="offers" itemscope itemtype="https://schema.org/Offer">
            <meta itemprop="price" content="3400">
            <meta itemprop="priceCurrency" content="RUB">
          </span>
        </div>
        </div></span>
        """
    )

    (card,) = extract_products(html, "http://shop.local/p/frame")

    assert card.title == "Рамка"
    assert card.price == Decimal("3400")
