"""Тесты discovery: robots, sitemap-index, приоритет URL, лимиты, остановка."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.crawling.discovery import canonicalize, classify, discover, extract_links
from app.crawling.fetcher import FetchLimits

DEMO = frozenset({"shop.local"})
NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
BASE = "http://shop.local"

PAGES = {
    "/robots.txt": (
        200,
        "text/plain",
        "User-agent: *\nDisallow: /admin\nSitemap: /sitemap-index.xml\n",
    ),
    "/sitemap-index.xml": (
        200,
        "application/xml",
        f'<?xml version="1.0"?><sitemapindex {NS}>'
        "<sitemap><loc>/sitemap-pages.xml</loc></sitemap></sitemapindex>",
    ),
    "/sitemap-pages.xml": (
        200,
        "application/xml",
        f'<?xml version="1.0"?><urlset {NS}>'
        "<url><loc>/catalog/</loc></url>"
        "<url><loc>/catalog/divan.html</loc></url>"
        "<url><loc>/catalog/stol.html</loc></url>"
        "<url><loc>/about.html</loc></url>"
        "</urlset>",
    ),
    "/catalog/": (
        200,
        "text/html",
        '<a href="/catalog/divan.html">Диван</a>'
        '<a href="/catalog/divan.html?utm_source=ya#top">дубль</a>'
        '<a href="/admin/secret.html">админка</a>'
        '<a href="http://other.example/x.html">чужой хост</a>'
        '<a href="mailto:shop@example.com">почта</a>',
    ),
    "/catalog/divan.html": (200, "text/html", '<a href="/catalog/stol.html">Стол</a>'),
    "/catalog/stol.html": (200, "text/html", "<p>Стол</p>"),
    "/about.html": (200, "text/html", '<a href="/catalog/">Каталог</a>'),
}


class _Handler(BaseHTTPRequestHandler):
    """Сервер-заглушка демо-магазина: 404 на всё, чего нет в PAGES."""

    def do_GET(self) -> None:  # noqa: N802 — имя задано базовым классом
        status_code, content_type, body = PAGES.get(
            self.path, (404, "text/html", "<h1>404</h1>")
        )
        payload = body.encode()
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        """Молча: вывод сервера в тестах не нужен."""


@pytest.fixture
def demo_server() -> Iterator[int]:
    """Локальный сервер; запросы идут на имя shop.local, соединение — на 127.0.0.1."""
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    httpd.server_close()


def run_discovery(port: int, **kwargs: object):
    """Вызов discover с подменой DNS: тест не зависит от внешней сети."""
    options: dict[str, object] = {"max_pages": 50, "max_depth": 1, **kwargs}
    return discover(
        f"http://shop.local:{port}/",
        demo_hosts=DEMO,
        strict=False,
        limits=FetchLimits(timeout_seconds=5),
        resolver=lambda host: ["127.0.0.1"],
        **options,  # type: ignore[arg-type]
    )


def test_canonicalize_drops_tracking_and_fragment() -> None:
    assert canonicalize("http://Shop.Local/catalog/?utm_source=ya&color=red#top") == (
        "http://shop.local/catalog?color=red"
    )


def test_classify_product_category_other() -> None:
    assert classify("http://shop.local/catalog/") == "category"
    assert classify("http://shop.local/catalog/divan.html") == "product"
    assert classify("http://shop.local/product/divan") == "product"
    assert classify("http://shop.local/about.html") == "other"


def test_extract_links_keeps_only_same_host() -> None:
    html = (
        '<a href="/a.html">A</a>'
        '<a href="https://shop.local/b.html">B</a>'
        '<a href="https://evil.example/c.html">C</a>'
        '<a href="mailto:x@y.z">M</a>'
    )
    links = extract_links(html, "https://shop.local/base.html", host="shop.local")
    assert links == ["https://shop.local/a.html", "https://shop.local/b.html"]


def test_discovery_finds_pages_through_sitemap_index(demo_server: int) -> None:
    report = run_discovery(demo_server)
    assert report.robots_fetched is True
    assert report.robots_disallowed is False
    assert report.sitemap_count == 4
    assert f"{BASE}:{demo_server}/catalog/divan.html" in report.product_urls
    assert f"{BASE}:{demo_server}/about.html" in report.other_urls


def test_robots_disallow_blocks_page_from_sitemap(demo_server: int) -> None:
    """Ссылка на /admin пришла со страницы, но robots её запрещает."""
    report = run_discovery(demo_server)
    assert report.blocked_by_robots >= 1
    assert not any("/admin/" in url for url in report.other_urls)


def test_external_host_is_not_followed(demo_server: int) -> None:
    report = run_discovery(demo_server)
    assert not any("other.example" in url for url in report.other_urls)


def test_duplicate_tracking_links_are_collapsed(demo_server: int) -> None:
    report = run_discovery(demo_server)
    divans = [url for url in report.product_urls if "divan.html" in url]
    assert len(divans) == len(set(divans))


def test_page_limit_is_reported(demo_server: int) -> None:
    report = run_discovery(demo_server, max_pages=2)
    assert any("лимит страниц" in error for error in report.errors)


def test_depth_zero_does_not_fetch_links(demo_server: int) -> None:
    """Глубина 0: страницы из sitemap известны, но ссылки с них не разворачиваются."""
    report = run_discovery(demo_server, max_depth=0)
    assert report.sitemap_count == 4
    assert not any("HTTP 404" in error for error in report.errors)
