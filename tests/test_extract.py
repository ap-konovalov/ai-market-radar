"""Порядок извлечения на уровне страницы: приоритет  и устойчивость к сбоям."""

from decimal import Decimal

import pytest

from app.crawling.extractors import extract as extract_module
from app.crawling.extractors.extract import PRIORITY, extract_page
from app.storage.models.enums import ExtractionMethod


def _json_ld_page(payload: str) -> str:
    return f'<html><head><script type="application/ld+json">{payload}</script></head></html>'


JSON_LD_PRODUCT = (
    '{"@type":"Product","name":"Фотоальбом из JSON-LD",'
    '"offers":{"@type":"Offer","price":"12900","priceCurrency":"RUB",'
    '"availability":"https://schema.org/InStock"}}'
)

MICRODATA_PRODUCT = """
<div itemscope itemtype="https://schema.org/Product">
  <span itemprop="name">Папка из Microdata</span>
  <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
    <meta itemprop="price" content="4400">
    <meta itemprop="priceCurrency" content="RUB">
  </div>
</div>
"""

HTML_ONLY_PRODUCT = """
<h1>Фоторамка</h1>
<span data-price="3400">3 400 ₽</span>
"""


def _mixed(json_ld: str, body: str) -> str:
    return (
        f'<html><head><script type="application/ld+json">{json_ld}</script>'
        f"</head><body>{body}</body></html>"
    )


def test_priority_table_prefers_structured_data() -> None:
    """Порядок способов зафиксирован кодом: JSON-LD → Microdata → HTML."""
    assert [method for method, _, _ in PRIORITY] == [
        ExtractionMethod.JSON_LD,
        ExtractionMethod.MICRODATA,
        ExtractionMethod.HTML,
    ]


def test_json_ld_wins_over_microdata_and_html() -> None:
    """Triple-страница: побеждает JSON-LD, остальные способы даже не пробуются."""
    html = _mixed(JSON_LD_PRODUCT, MICRODATA_PRODUCT + HTML_ONLY_PRODUCT)

    result = extract_page(html, "http://shop.local/p/a4")

    assert result.method is ExtractionMethod.JSON_LD
    assert result.extractor_version == "json-ld-2"
    assert [card.title for card in result.products] == ["Фотоальбом из JSON-LD"]
    assert result.tried == ("json_ld:1",)


def test_microdata_wins_over_html() -> None:
    """JSON-LD нет — побеждает Microdata, HTML-фолбэк не вызывается."""
    html = f"<html><body>{MICRODATA_PRODUCT}{HTML_ONLY_PRODUCT}</body></html>"

    result = extract_page(html, "http://shop.local/p/folder")

    assert result.method is ExtractionMethod.MICRODATA
    assert result.tried == ("json_ld:0", "microdata:1")
    assert result.products[0].title == "Папка из Microdata"


def test_html_is_the_last_resort() -> None:
    """Разметки нет совсем — карточка из HTML с потолком уверенности 0.600."""
    result = extract_page(f"<html><body>{HTML_ONLY_PRODUCT}</body></html>", "http://shop.local/p/f")

    assert result.method is ExtractionMethod.HTML
    assert result.extractor_version == "html-1"
    assert result.tried == ("json_ld:0", "microdata:0", "html:1")
    assert result.products[0].confidence <= Decimal("0.600")


def test_empty_json_ld_yields_to_microdata() -> None:
    """BreadcrumbList — разметка есть, товара нет: пустой результат не считается победой."""
    html = f"""<html><head><script type="application/ld+json">
    {{"@type":"BreadcrumbList","itemListElement":[]}}
    </script></head><body>{MICRODATA_PRODUCT}</body></html>"""

    result = extract_page(html, "http://shop.local/p/folder")

    assert result.method is ExtractionMethod.MICRODATA
    assert result.tried == ("json_ld:0", "microdata:1")


def test_page_without_any_markup_has_no_method() -> None:
    """«О нас»: карточек нет, способ не назначен, но страница не считается ошибкой."""
    result = extract_page("<html><body><h1>О мастерской</h1></body></html>", "http://shop.local/about")

    assert result.has_products is False
    assert result.method is None
    assert result.extractor_version is None
    assert result.tried == ("json_ld:0", "microdata:0", "html:0")
    assert result.errors == ()


def test_broken_extractor_does_not_kill_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """Исключение внутри одного способа помечается в tried, остальные продолжают работу."""

    def boom(html: str, page_url: str) -> list:
        raise ValueError("сломанный разбор")

    broken = (
        (ExtractionMethod.JSON_LD, boom, "json-ld-2"),
        *PRIORITY[1:],
    )
    monkeypatch.setattr(extract_module, "PRIORITY", broken)
    html = f"<html><body>{MICRODATA_PRODUCT}</body></html>"

    result = extract_page(html, "http://shop.local/p/folder")

    assert result.method is ExtractionMethod.MICRODATA
    assert result.tried == ("json_ld:error", "microdata:1")
    assert any("json_ld: ValueError" in error for error in result.errors)


def test_card_url_is_replaced_with_canonical() -> None:
    """Адрес карточки, совпавший с адресом страницы, меняется на canonical."""
    html = (
        '<html><head><link rel="canonical" href="/catalog/a4.html">'
        f'<script type="application/ld+json">{JSON_LD_PRODUCT}</script></head></html>'
    )

    result = extract_page(html, "http://shop.local/catalog/a4.html?utm_source=list")

    assert result.canonical_url == "http://shop.local/catalog/a4.html"
    assert result.canonical_source == 'link[rel="canonical"]'
    (card,) = result.products
    assert card.product_url == "http://shop.local/catalog/a4.html"


def test_variant_urls_are_not_overwritten() -> None:
    """У варианта ProductGroup свой адрес: он не совпадает со страницей и остаётся как есть."""
    payload = """{"@type":"ProductGroup","name":"Фотоальбом","hasVariant":[
        {"@type":"Product","name":"Фотоальбом чёрный","url":"http://shop.local/p/a4-black",
         "offers":{"@type":"Offer","price":"12900","priceCurrency":"RUB"}}]}"""
    html = (
        '<html><head><link rel="canonical" href="/catalog/a4.html">'
        f'<script type="application/ld+json">{payload}</script></head></html>'
    )

    result = extract_page(html, "http://shop.local/catalog/a4.html")

    (card,) = result.products
    assert card.product_url == "http://shop.local/p/a4-black"
