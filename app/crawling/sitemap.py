"""Читает карту сайта и возвращает адреса страниц из неё."""

import gzip
import io
from dataclasses import dataclass, field
from urllib.parse import urljoin

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from app.crawling.dns import Resolver, system_resolver
from app.crawling.fetcher import FetchError, FetchLimits, fetch_page
from app.crawling.policies import PolicyViolation

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


class SitemapError(ValueError):
    """sitemap прочитать нельзя: битый XML, gzip или превышен лимит."""


@dataclass(frozen=True)
class SitemapResult:
    """Что нашлось: страницы сайта, вложенные sitemap и причины отказов."""

    urls: tuple[str, ...] = ()
    children: tuple[str, ...] = ()
    errors: list[str] = field(default_factory=list)


def _decompress(body: bytes) -> bytes:
    """Распаковывает gzip-поток по магическим байтам, а не по расширению в URL."""
    if not body.startswith(b"\x1f\x8b"):
        return body
    with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
        return stream.read()


def parse_sitemap(body: bytes, *, base_url: str, max_urls: int) -> SitemapResult:
    """Разбирает один документ: urlset даёт страницы, sitemapindex — вложенные sitemap."""
    try:
        root = ElementTree.fromstring(_decompress(body))
    except (ElementTree.ParseError, OSError, EOFError, DefusedXmlException) as exc:
        raise SitemapError(f"не удалось разобрать XML: {exc}") from exc

    if root.tag == f"{NS}sitemapindex":
        children = [
            urljoin(base_url, loc.text.strip())
            for loc in root.iter(f"{NS}loc")
            if loc.text and loc.text.strip()
        ]
        return SitemapResult(children=tuple(children[:max_urls]))

    if root.tag != f"{NS}urlset":
        raise SitemapError(f"неизвестный корень документа: {root.tag}")

    urls = [
        urljoin(base_url, loc.text.strip())
        for loc in root.iter(f"{NS}loc")
        if loc.text and loc.text.strip()
    ]
    if len(urls) > max_urls:
        raise SitemapError(f"sitemap содержит {len(urls)} URL, лимит {max_urls}")
    return SitemapResult(urls=tuple(dict.fromkeys(urls)))


def load_sitemap_tree(
    candidates: list[str],
    *,
    demo_hosts: frozenset[str],
    strict: bool,
    limits: FetchLimits | None = None,
    max_sitemaps: int = 10,
    max_urls_per_sitemap: int = 5000,
    resolver: Resolver = system_resolver,
) -> SitemapResult:
    """Обходит индекс в ширину: кандидаты из robots.txt, затем вложенные sitemap."""
    fetched = 0
    queue = list(candidates)
    seen: set[str] = set()
    urls: list[str] = []
    errors: list[str] = []

    while queue and fetched < max_sitemaps:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        fetched += 1
        try:
            page = fetch_page(
                url,
                demo_hosts=demo_hosts,
                strict=strict,
                limits=limits,
                resolver=resolver,
            )
        except (FetchError, PolicyViolation) as exc:
            errors.append(f"{url}: {exc}")
            continue
        if page.status_code != 200:
            errors.append(f"{url}: HTTP {page.status_code}")
            continue
        try:
            result = parse_sitemap(page.content, base_url=url, max_urls=max_urls_per_sitemap)
        except SitemapError as exc:
            errors.append(f"{url}: {exc}")
            continue
        urls.extend(result.urls)
        queue.extend(result.children)

    if queue:
        errors.append(f"лимит sitemap исчерпан ({max_sitemaps}), осталось {len(queue)}")
    return SitemapResult(urls=tuple(dict.fromkeys(urls)), errors=errors)
