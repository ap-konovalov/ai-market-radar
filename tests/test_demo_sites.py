"""Тесты демо-сайтов: генератор создаёт структуру, которую discovery может обойти."""

import gzip
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import pytest

from app.crawling.discovery import discover
from app.crawling.fetcher import FetchLimits

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GENERATOR = PROJECT_ROOT / "demo-sites" / "generate.py"
CATALOG = PROJECT_ROOT / "demo-sites" / "catalog.json"


@pytest.fixture(scope="module")
def demo_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Один прогон генератора на все тесты модуля."""
    out = tmp_path_factory.mktemp("demo-sites")
    subprocess.run(
        [
            sys.executable,
            str(GENERATOR),
            "--out",
            str(out),
            "--base-url",
            "http://shop.local:8090",
        ],
        check=True,
        capture_output=True,
    )
    return out


def test_generator_writes_expected_files(demo_root: Path) -> None:
    site = demo_root / "own-store"
    for name in (
        "index.html",
        "robots.txt",
        "sitemap.xml",
        "sitemap-index.xml",
        "sitemap-catalog.xml",
        "sitemap-products.xml.gz",
        "catalog/index.html",
        "catalog/watch-case.html",
        "admin/index.html",
        "cart/index.html",
    ):
        assert (site / name).exists(), f"нет файла {name}"


def test_robots_declares_sitemap_and_closes_service_sections(demo_root: Path) -> None:
    robots = (demo_root / "own-store" / "robots.txt").read_text(encoding="utf-8")
    assert "Sitemap: http://shop.local:8090/own-store/sitemap-index.xml" in robots
    assert "Disallow: /own-store/admin/" in robots
    assert "Disallow: /own-store/cart/" in robots


def test_sitemap_index_points_to_existing_files(demo_root: Path) -> None:
    index = (demo_root / "own-store" / "sitemap-index.xml").read_text(encoding="utf-8")
    assert "sitemap-catalog.xml" in index
    assert "sitemap-products.xml.gz" in index


def test_gzip_sitemap_is_valid(demo_root: Path) -> None:
    body = gzip.decompress((demo_root / "own-store" / "sitemap-products.xml.gz").read_bytes())
    assert b"catalog/watch-case.html" in body


def test_flat_mode_puts_site_at_host_root(tmp_path: Path) -> None:
    """В Docker сайт живёт в корне имени хоста: префикса в правилах robots нет."""
    subprocess.run(
        [
            sys.executable,
            str(GENERATOR),
            "--out",
            str(tmp_path),
            "--base-url",
            "http://own-store",
            "--flat",
        ],
        check=True,
        capture_output=True,
    )
    robots = (tmp_path / "own-store" / "robots.txt").read_text(encoding="utf-8")
    assert "Disallow: /admin/" in robots
    assert "Sitemap: http://own-store/sitemap-index.xml" in robots


def test_catalog_has_v1_and_v2_versions() -> None:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    for site in catalog["sites"]:
        for product in site["products"]:
            assert set(product["versions"]) == {"v1", "v2"}


def test_flat_mode_with_slug_template_gives_each_site_own_host(tmp_path: Path) -> None:
    """Шаблон `{slug}` подставляет имя сайта: иначе оба сайта объявили бы один хост."""
    subprocess.run(
        [
            sys.executable,
            str(GENERATOR),
            "--out",
            str(tmp_path),
            "--base-url",
            "http://{slug}",
            "--flat",
        ],
        check=True,
        capture_output=True,
    )
    own = (tmp_path / "own-store" / "sitemap-index.xml").read_text(encoding="utf-8")
    competitor = (tmp_path / "competitor-a" / "sitemap-index.xml").read_text(encoding="utf-8")
    assert "http://own-store/" in own
    assert "own-store" not in competitor
    assert "http://competitor-a/" in competitor


@pytest.fixture(scope="module")
def demo_server(demo_root: Path) -> Iterator[int]:
    """Раздаёт собранные сайты по HTTP: discovery ходит по ним, а не по файлам."""
    handler = partial(SimpleHTTPRequestHandler, directory=str(demo_root))
    httpd = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    httpd.server_close()


def test_discovery_walks_generated_demo_site(demo_server: int) -> None:
    """Сквозная проверка: свой генератор → свой обходчик, без ручных подстановок."""
    report = discover(
        f"http://shop.local:{demo_server}/own-store/",
        demo_hosts=frozenset({"shop.local"}),
        strict=False,
        limits=FetchLimits(timeout_seconds=5),
        resolver=lambda host: ["127.0.0.1"],
        max_pages=50,
        max_depth=2,
    )
    products = [url.split("/own-store")[-1] for url in report.product_urls]
    assert "/catalog/watch-case.html" in products
    assert len(products) == 8
    assert report.blocked_by_robots == 2
    assert not any("/admin/" in url for url in report.other_urls)
    assert not any("/cart/" in url for url in report.other_urls)
