"""Проверяет открытие внутренних демо-адресов из браузера."""

import pytest

from frontend.utils.links import browser_url


@pytest.mark.parametrize("host", ["own-store", "competitor-a", "competitor-b", "competitor-c"])
def test_demo_card_link_uses_published_address(host: str) -> None:
    url = f"http://{host}/catalog/frame-13x18.html?variant=leather#reviews"
    assert browser_url(url) == (
        f"http://localhost:8081/{host}/catalog/frame-13x18.html?variant=leather#reviews"
    )


def test_shared_demo_host_preserves_site_prefix() -> None:
    url = "http://demo-sites/competitor-b/catalog/frame-13x18.html"
    assert browser_url(url) == "http://localhost:8081/competitor-b/catalog/frame-13x18.html"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.ru/catalog/frame.html?variant=1#reviews",
        "http://competitor-b.example.ru/catalog/frame.html",
        "http://localhost:8081/competitor-b/catalog/frame-13x18.html",
        "http://127.0.0.1:8090/own-store/catalog/watch-case.html",
        "http://competitor-b:9090/catalog/frame.html",
    ],
)
def test_other_addresses_are_preserved(url: str) -> None:
    assert browser_url(url) == url
