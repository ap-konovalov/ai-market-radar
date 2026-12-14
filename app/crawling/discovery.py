"""Находит страницы сайта через правила сайта, карту страниц и внутренние ссылки."""

import re
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import urljoin, urlsplit, urlunsplit

from app.crawling.bounds import RateLimiter, in_scope, scope_of
from app.crawling.dns import Resolver, system_resolver
from app.crawling.fetcher import FetchError, FetchLimits, fetch_page
from app.crawling.policies import PolicyViolation, normalize_host
from app.crawling.robots import RobotsPolicy, load_robots
from app.crawling.sitemap import SitemapResult, load_sitemap_tree

SITEMAP_CANDIDATES = ("/sitemap.xml", "/sitemap_index.xml", "/sitemap-index.xml")
_LINK = re.compile(r"""<a\s[^>]*href\s*=\s*["']([^"'#]+)""", re.IGNORECASE)
DROP_PARAMS = re.compile(r"(utm_[a-z]+|from|gclid|yclid|fbclid)=[^&]*&?", re.IGNORECASE)

PRODUCT_HINTS = ("/product", "/item", "/tovar", "/goods", "/p/")
CATEGORY_HINTS = ("/category", "/catalog", "/collection", "/kategorii", "/razdel")
FILE_SUFFIXES = (".html", ".htm", ".php", ".asp", ".aspx")


@dataclass(frozen=True)
class UrlKind:
    """Классификация адреса: карточка товара, категория или прочее."""

    url: str
    kind: str


@dataclass
class DiscoveryReport:
    """Сводка обхода: что нашли, что отбросили и почему."""

    base_url: str
    path_scope: str = ""
    robots_fetched: bool = False
    robots_disallowed: bool = False
    sitemap_count: int = 0
    product_urls: list[str] = field(default_factory=list)
    category_urls: list[str] = field(default_factory=list)
    other_urls: list[str] = field(default_factory=list)
    blocked_by_robots: int = 0
    
    skipped_out_of_scope: int = 0
    errors: list[str] = field(default_factory=list)


def canonicalize(url: str) -> str:
    """Убирает фрагмент и метки аналитики, приводит хост к нижнему регистру, сохраняет порт."""
    parts = urlsplit(url)
    query = DROP_PARAMS.sub("", parts.query).strip("&")
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    netloc = normalize_host(parts.hostname or "")
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme.lower(), netloc, path, query, ""))


def classify(url: str) -> str:
    """По адресу определяет, похожа ли страница на товар, раздел каталога или что-то другое."""
    path = urlsplit(url).path.lower()
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if any(hint in path for hint in PRODUCT_HINTS) and last != "index.html":
        return "product"
    if any(hint in path for hint in CATEGORY_HINTS):
        if last.endswith(FILE_SUFFIXES) and last != "index.html":
            return "product"
        return "category"
    return "other"


def _same_site(url: str, host: str) -> bool:
    """Внутренний ли это адрес: тот же хост. Sitemap чужого сайта читать не нужно."""
    parsed = urlsplit(url)
    return parsed.scheme in {"http", "https"} and normalize_host(parsed.hostname or "") == host


def extract_links(html: str, page_url: str, *, host: str) -> list[str]:
    """Внутренние ссылки страницы: только тот же хост, без javascript: и mailto:."""
    links: list[str] = []
    for raw in _LINK.findall(html):
        href = unescape(raw.strip())
        if not href:
            continue
        absolute = urljoin(page_url, href)
        parts = urlsplit(absolute)
        if parts.scheme not in {"http", "https"}:
            continue
        if normalize_host(parts.hostname or "") != host:
            continue
        links.append(canonicalize(absolute))
    return list(dict.fromkeys(links))


def discover(
    base_url: str,
    *,
    demo_hosts: frozenset[str],
    strict: bool,
    limits: FetchLimits | None = None,
    max_pages: int = 200,
    max_depth: int = 2,
    max_sitemaps: int = 10,
    path_scope: str = "",
    rate_limit_seconds: float = 0.0,
    resolver: Resolver = system_resolver,
) -> DiscoveryReport:
    """Обходит сайт: sitemap даёт затравку, дальше — ссылки с категорий вглубь до max_depth.

    path_scope ограничивает работу веткой пути, rate_limit_seconds — частоту запросов.
    Оба параметра нужны для чужих сайтов: сайт конкурента нельзя обойти целиком «на всякий случай».
    """
    report = DiscoveryReport(base_url=base_url, path_scope=path_scope)
    scope = scope_of(base_url, path_scope)
    limiter = RateLimiter(delay_seconds=rate_limit_seconds)
    host = normalize_host(urlsplit(base_url).hostname or "")
    robots: RobotsPolicy = load_robots(
        base_url,
        demo_hosts=demo_hosts,
        strict=strict,
        limits=limits,
        resolver=resolver,
    )
    report.robots_fetched = robots.fetched
    report.robots_disallowed = not robots.allows("/")

    fallback = [urljoin(base_url, path) for path in SITEMAP_CANDIDATES]
    
    
    candidates = [url for url in robots.sitemaps if _same_site(url, host)]
    tree: SitemapResult = load_sitemap_tree(
        [*candidates, *fallback],
        demo_hosts=demo_hosts,
        strict=strict,
        limits=limits,
        max_sitemaps=max_sitemaps,
        resolver=resolver,
    )
    report.sitemap_count = len(tree.urls)
    
    
    report.errors.extend(
        error
        for error in tree.errors
        if not (any(error.startswith(url) for url in fallback) and "HTTP 404" in error)
    )

    
    inside = [url for url in tree.urls if in_scope(url, scope)]
    report.skipped_out_of_scope += len(tree.urls) - len(inside)
    queue: list[tuple[str, int]] = [(url, 0) for url in inside]
    if not queue:
        queue = [(canonicalize(base_url), 0)]
    seen: set[str] = set()

    while queue:
        if len(seen) >= max_pages:
            report.errors.append(f"достигнут лимит страниц ({max_pages})")
            break

        url, depth = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)

        
        if not in_scope(url, scope):
            report.skipped_out_of_scope += 1
            continue

        
        if not robots.allows(url):
            report.blocked_by_robots += 1
            continue

        kind = classify(url)
        if kind == "product":
            report.product_urls.append(url)
        elif kind == "category":
            report.category_urls.append(url)
        else:
            report.other_urls.append(url)

        if kind == "product" or depth >= max_depth:
            continue

        
        limiter.wait()
        try:
            page = fetch_page(
                url,
                demo_hosts=demo_hosts,
                strict=strict,
                limits=limits,
                resolver=resolver,
            )
        except (FetchError, PolicyViolation) as exc:
            report.errors.append(f"{url}: {exc}")
            continue
        if page.status_code != 200:
            report.errors.append(f"{url}: HTTP {page.status_code}")
            continue
        for link in extract_links(page.text, page.url, host=host):
            if link not in seen and in_scope(link, scope):
                queue.append((link, depth + 1))

    return report
