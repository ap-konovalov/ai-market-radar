"""HTML-фолбэк: Open Graph, h1, data-price и защита от «карточки на каждой странице»."""

from decimal import Decimal

from app.crawling.extractors.html_fallback import extract_products
from app.storage.models.enums import AvailabilityStatus, ExtractionMethod, PriceType


def _page(head: str, body: str = "") -> str:
    return f"<html><head>{head}</head><body>{body}</body></html>"


def test_og_tags_become_a_card() -> None:
    """Полный набор og:*-метатегов даёт карточку без Schema.org."""
    html = _page(
        """
        <meta property="og:type" content="product">
        <meta property="og:title" content="Фотоальбом А4">
        <meta property="og:description" content="Тканевая обложка, 30 листов">
        <meta property="og:image" content="http://shop.local/img/a4.jpg">
        <meta property="product:price:amount" content="12900.00">
        <meta property="product:price:currency" content="RUB">
        <meta property="product:original_price:amount" content="15900.00">
        <meta property="product:brand" content="Кожа и буквы">
        <meta property="og:availability" content="instock">
        """,
        "<h1>Фотоальбом А4</h1>",
    )

    (card,) = extract_products(html, "http://shop.local/catalog/a4.html")

    assert card.title == "Фотоальбом А4"
    assert card.price == Decimal("12900.00")
    assert card.currency == "RUB"
    assert card.original_price == Decimal("15900.00")
    assert card.brand == "Кожа и буквы"
    assert card.description == "Тканевая обложка, 30 листов"
    assert card.images == ["http://shop.local/img/a4.jpg"]
    assert card.availability is AvailabilityStatus.IN_STOCK
    assert card.method is ExtractionMethod.HTML
    assert card.field_sources["price"] == "meta product:price:amount"
    assert card.field_sources["images"] == "og:image"


def test_h1_is_title_when_og_title_missing() -> None:
    """Без og:title заголовком становится первый h1, а не <title> с названием сайта.

    Голое число в data-price не содержит валюты, а соседний текст со «₽» не читается:
    HTML-фолбэк не угадывает валюту по всей странице, поэтому здесь currency = None.
    """
    html = _page(
        "",
        """
        <h1>Фоторамка 10×15</h1>
        <span data-price="3400">3 400 ₽</span>
        """,
    )

    (card,) = extract_products(html, "http://shop.local/p/frame")

    assert card.title == "Фоторамка 10×15"
    assert card.price == Decimal("3400")
    assert card.currency is None
    assert card.field_sources["price"] == "data-атрибут"
    assert "currency" in card.quality_json()["missing"]


def test_price_from_element_with_price_class() -> None:
    """data-атрибутов нет — цена берётся из элемента с классом price."""
    html = _page(
        "",
        """
        <h1>Папка для монет</h1>
        <div class="product-price">4 900 ₽</div>
        """,
    )

    (card,) = extract_products(html, "http://shop.local/p/coins")

    assert card.price == Decimal("4900")
    assert card.price_text == "4 900 ₽"
    assert card.field_sources["price"] == "элемент с классом price"


def test_page_without_product_signs_gives_no_card() -> None:
    """Заголовок есть, цены и og:type=product нет — это «О нас», а не товар."""
    html = _page(
        '<meta property="og:title" content="О мастерской">',
        "<h1>О мастерской</h1><p>Работаем с 2014 года.</p>",
    )

    assert extract_products(html, "http://shop.local/about") == []


def test_page_without_title_gives_no_card() -> None:
    """og:type=product без заголовка — карточка без имени бесполезна."""
    html = _page(
        """
        <meta property="og:type" content="product">
        <meta property="product:price:amount" content="12900">
        """
    )

    assert extract_products(html, "http://shop.local/p/nameless") == []


def test_price_range_is_marked_unknown() -> None:
    """Диапазон цен — это не цена товара: тип unknown и пометка для Price Index."""
    html = _page(
        """
        <meta property="og:title" content="Шкатулка">
        <meta property="product:price:currency" content="RUB">
        """,
        '<span data-price="4 900 – 6 900">4 900 – 6 900 ₽</span>',
    )

    (card,) = extract_products(html, "http://shop.local/p/box")

    assert card.price == Decimal("4900")
    assert card.price_type is PriceType.UNKNOWN
    assert any("unknown" in note for note in card.notes)


def test_canonical_link_wins_over_page_url() -> None:
    """Адрес карточки — canonical из HTML, а не адрес с параметрами фильтра."""
    html = _page(
        """
        <link rel="canonical" href="/catalog/a4.html">
        <meta property="og:title" content="Фотоальбом А4">
        <meta property="product:price:amount" content="12900">
        """,
        "<h1>Фотоальбом А4</h1>",
    )

    (card,) = extract_products(html, "http://shop.local/catalog/a4.html?from=list")

    assert card.product_url == "http://shop.local/catalog/a4.html"
    assert card.field_sources["product_url"] == 'link[rel="canonical"]'


def test_foreign_canonical_is_ignored() -> None:
    """Canonical с чужого хоста не подменяет адрес карточки."""
    html = _page(
        """
        <link rel="canonical" href="https://other-market.example/a4.html">
        <meta property="og:title" content="Фотоальбом А4">
        <meta property="product:price:amount" content="12900">
        """
    )

    (card,) = extract_products(html, "http://shop.local/catalog/a4.html")

    assert card.product_url == "http://shop.local/catalog/a4.html"
    assert card.field_sources["product_url"] == "page-url"
