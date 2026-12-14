"""Этап 5: несколько конкурентов, границы обхода и изоляция данных по источникам."""

import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import pytest

from app.crawling.bounds import in_scope, scope_of
from app.crawling.discovery import discover
from app.crawling.extractors.extract import extract_page
from app.crawling.fetcher import FetchLimits

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GENERATOR = PROJECT_ROOT / "demo-sites" / "generate.py"
CATALOG = PROJECT_ROOT / "demo-sites" / "catalog.json"


def _generate(out: Path, *, base_url: str, flat: bool) -> None:
    args = [sys.executable, str(GENERATOR), "--out", str(out), "--base-url", base_url]
    if flat:
        args.append("--flat")
    subprocess.run(args, check=True, capture_output=True)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Все демо-сайты в flat-режиме: у каждого свой корень, как у виртуальных хостов."""
    out = tmp_path_factory.mktemp("stage5-flat")
    _generate(out, base_url="http://{slug}", flat=True)
    return out


@pytest.fixture(scope="module")
def served(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, str]]:
    """Один сайт, собранный под конкретный порт: ссылки в нём ведут на живой сервер."""
    out = tmp_path_factory.mktemp("stage5-served")
    httpd = HTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(out)))
    port = httpd.server_port
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _generate(out, base_url=f"http://shop.local:{port}", flat=False)
    yield f"http://shop.local:{port}", str(out)
    httpd.shutdown()
    httpd.server_close()


def _resolve(host: str) -> list[str]:
    return ["127.0.0.1"]


def test_two_new_competitors_are_in_catalog() -> None:
    """Каталог содержит три конкурента: требование этапа «можно добавить три»."""
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    sites = {site["slug"]: site for site in data["sites"]}

    assert set(sites) == {"own-store", "competitor-a", "competitor-b", "competitor-c"}
    assert [site["markup"] for site in data["sites"]] == ["json_ld", "json_ld", "microdata", "html"]


@pytest.mark.parametrize(
    ("slug", "method"),
    [
        ("own-store", "json_ld"),
        ("competitor-a", "json_ld"),
        ("competitor-b", "microdata"),
        ("competitor-c", "html"),
    ],
)
def test_each_site_uses_its_markup_on_live_pages(slug: str, method: str, built: Path) -> None:
    """Живая страница каждого демо-сайта даёт карточку своим способом извлечения."""
    html = (built / slug / "catalog" / "album-a4-horizontal.html").read_text(encoding="utf-8")

    result = extract_page(html, f"http://{slug}/catalog/album-a4-horizontal.html")

    assert result.method is not None
    assert result.method.value == method
    assert len(result.products) == 1
    assert result.products[0].price is not None


def test_discovery_respects_path_scope(served: tuple[str, str]) -> None:
    """Граница `/catalog` оставляет только карточки каталога: прочие ветки не обходятся."""
    base_url, _ = served

    report = discover(
        f"{base_url}/own-store",
        demo_hosts=frozenset({"shop.local"}),
        strict=False,
        limits=FetchLimits(timeout_seconds=5),
        resolver=_resolve,
        path_scope="/catalog",
        max_pages=50,
        max_depth=3,
    )

    assert len(report.product_urls) == 8
    assert not report.other_urls
    assert all("/own-store/catalog/" in url for url in report.product_urls)


def test_discovery_without_scope_stays_inside_base_path(served: tuple[str, str]) -> None:
    """Источник в подпапке не выходит за неё, даже если path_scope пуст."""
    base_url, _ = served
    scope = scope_of(f"{base_url}/own-store/", "")

    report = discover(
        f"{base_url}/own-store/",
        demo_hosts=frozenset({"shop.local"}),
        strict=False,
        limits=FetchLimits(timeout_seconds=5),
        resolver=_resolve,
        max_pages=50,
        max_depth=2,
    )

    visited = [*report.other_urls, *report.product_urls, *report.category_urls]
    assert visited
    assert [url for url in visited if not in_scope(url, scope)] == []


def test_discovery_scope_of_root_covers_whole_site(served: tuple[str, str]) -> None:
    """Сайт без подпапки обходится целиком: это режим Docker с виртуальными хостами."""
    base_url, _ = served

    report = discover(
        f"{base_url}/own-store/",
        demo_hosts=frozenset({"shop.local"}),
        strict=False,
        limits=FetchLimits(timeout_seconds=5),
        resolver=_resolve,
        max_pages=50,
        max_depth=2,
    )

    assert len(report.product_urls) == 8
    # `/admin/` и `/cart/` закрыты robots.txt и потому отброшены.
    assert report.blocked_by_robots == 2
    assert not any("/admin/" in url for url in report.other_urls)


def test_scope_outside_sitemap_is_counted(served: tuple[str, str]) -> None:
    """Sitemap всего сайта, но scope `/catalog` внутри подпапки: лишние адреса посчитаны."""
    base_url, _ = served

    report = discover(
        f"{base_url}/own-store",
        demo_hosts=frozenset({"shop.local"}),
        strict=False,
        limits=FetchLimits(timeout_seconds=5),
        resolver=_resolve,
        path_scope="/catalog/products",
        max_pages=50,
        max_depth=1,
    )

    # Sitemap объявляет и `/own-store/index.html`: он вне ветки `/catalog/products`.
    assert report.skipped_out_of_scope >= 1
    assert report.product_urls == []


def test_same_slug_on_two_sites_gives_different_cards(built: Path) -> None:
    """Одинаковый slug товара на двух сайтах — разные карточки: цена и название различаются."""
    cards = {}
    for slug in ("competitor-a", "competitor-b"):
        html = (built / slug / "catalog" / "album-a4-horizontal.html").read_text(encoding="utf-8")
        result = extract_page(html, f"http://{slug}/catalog/album-a4-horizontal.html")
        cards[slug] = result.products[0]

    assert cards["competitor-a"].title != cards["competitor-b"].title
    assert cards["competitor-a"].price != cards["competitor-b"].price
