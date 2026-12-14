"""Выбирает способ извлечения, который первым нашёл товары на странице."""

from dataclasses import dataclass, replace

from app.crawling.discovery import canonicalize
from app.crawling.extractors import html_fallback, json_ld, microdata
from app.crawling.extractors.canonical import read_canonical
from app.crawling.extractors.models import ExtractedProduct
from app.storage.models.enums import ExtractionMethod

PRIORITY = (
    (ExtractionMethod.JSON_LD, json_ld.extract_products, json_ld.EXTRACTOR_VERSION),
    (ExtractionMethod.MICRODATA, microdata.extract_products, microdata.EXTRACTOR_VERSION),
    (ExtractionMethod.HTML, html_fallback.extract_products, html_fallback.EXTRACTOR_VERSION),
)


@dataclass(frozen=True)
class PageExtraction:
    """Итог одной страницы: карточки, победивший способ и что пробовали."""

    page_url: str
    canonical_url: str
    canonical_source: str
    products: tuple[ExtractedProduct, ...] = ()
    method: ExtractionMethod | None = None
    extractor_version: str | None = None
    tried: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def has_products(self) -> bool:
        """Пустая страница — та, где ни один способ не дал карточки."""
        return bool(self.products)


def _page_url_for(card: ExtractedProduct, page_url: str, canonical_url: str) -> str:
    """Адрес карточки, совпавший с адресом страницы, заменяется каноническим.

    Настоящие адреса вариантов ProductGroup не трогаем: у них свой URL, отличный от страницы.
    """
    if canonicalize(card.product_url) == canonicalize(page_url):
        return canonical_url
    return card.product_url


def extract_page(html: str, page_url: str) -> PageExtraction:
    """Перебирает способы по и останавливается на первом, давшем карточки."""
    canonical = read_canonical(html, page_url)
    tried: list[str] = []
    errors: list[str] = []

    for method, extractor, version in PRIORITY:
        try:
            cards = extractor(html, page_url)
        except Exception as error:  
            errors.append(f"{method.value}: {type(error).__name__}: {error}")
            tried.append(f"{method.value}:error")
            continue
        tried.append(f"{method.value}:{len(cards)}")
        if not cards:
            continue
        normalized = tuple(
            replace(card, product_url=_page_url_for(card, page_url, canonical.url))
            for card in cards
        )
        return PageExtraction(
            page_url=page_url,
            canonical_url=canonical.url,
            canonical_source=canonical.source,
            products=normalized,
            method=method,
            extractor_version=version,
            tried=tuple(tried),
            errors=tuple(errors),
        )

    return PageExtraction(
        page_url=page_url,
        canonical_url=canonical.url,
        canonical_source=canonical.source,
        tried=tuple(tried),
        errors=tuple(errors),
    )
