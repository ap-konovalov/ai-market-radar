"""Границы обхода: разрешённая ветка пути и пауза между запросами к домену."""

import pytest

from app.crawling.bounds import RateLimiter, in_scope, scope_of


@pytest.mark.parametrize(
    ("url", "scope", "expected"),
    [
        ("http://shop.local/catalog/a.html", "", True),
        ("http://shop.local/about", "/catalog", False),
        ("http://shop.local/catalog", "/catalog", True),
        ("http://shop.local/catalog/", "/catalog", True),
        ("http://shop.local/catalog/a.html", "/catalog", True),
        ("http://shop.local/catalog/sale/a.html", "/catalog", True),
        # Префикс строки не должен считаться вложенностью: это другая ветка.
        ("http://shop.local/catalog-archive/a.html", "/catalog", False),
        ("http://shop.local/catalog.html", "/catalog", False),
        ("http://shop.local/catalog/a.html", "/catalog/sale", False),
        ("http://shop.local/catalog/sale", "/catalog/sale/", True),
    ],
)
def test_in_scope_compares_path_segments(url: str, scope: str, expected: bool) -> None:
    """`/catalog` покрывает себя и вложенное, но не `/catalog-archive`."""
    assert in_scope(url, scope) is expected


@pytest.mark.parametrize(
    ("base_url", "path_scope", "expected"),
    [
        ("http://shop.local", "", ""),
        ("http://shop.local/", "", ""),
        ("http://shop.local/catalog", "", "/catalog"),
        ("http://shop.local/catalog/", "", "/catalog"),
        ("http://shop.local/catalog/sale", "", "/catalog/sale"),
        # Scope задан относительно base_url: `shop` + `/catalog` → `/shop/catalog`.
        ("http://shop.local", "/catalog", "/catalog"),
        ("http://shop.local", "catalog", "/catalog"),
        ("http://shop.local/", "/catalog/", "/catalog"),
        ("http://shop.local/shop", "/catalog", "/shop/catalog"),
        ("http://shop.local/catalog", "/sale", "/catalog/sale"),
    ],
)
def test_scope_of_combines_base_path_and_scope(
    base_url: str, path_scope: str, expected: str
) -> None:
    """Пустой scope — путь base_url; заданный — добавляется к нему."""
    assert scope_of(base_url, path_scope) == expected


def test_scope_of_base_url_with_subfolder_stays_inside() -> None:
    """Источник `http://host/own-store` не обходит `/about` того же хоста."""
    scope = scope_of("http://host/own-store", "")

    assert in_scope("http://host/own-store/catalog/a.html", scope) is True
    assert in_scope("http://host/about", scope) is False


def test_rate_limiter_sleeps_the_remaining_time() -> None:
    """Пауза считается от предыдущего запроса: второй вызов ждёт остаток, а не полный интервал."""
    clock = {"now": 100.0}
    slept: list[float] = []

    def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        clock["now"] += seconds

    limiter = RateLimiter(delay_seconds=1.0, _sleep=fake_sleep)
    limiter._now = lambda: clock["now"]  # type: ignore[method-assign]

    limiter.wait()
    clock["now"] += 0.25
    limiter.wait()

    assert slept == [pytest.approx(0.75)]


def test_rate_limiter_without_delay_does_not_sleep() -> None:
    """Пауза 0 — обычный режим демо-сайтов: ожидания нет."""
    slept: list[float] = []
    limiter = RateLimiter(delay_seconds=0, _sleep=slept.append)

    limiter.wait()
    limiter.wait()

    assert slept == []


def test_rate_limiter_skips_sleep_when_interval_already_passed() -> None:
    """Если с прошлого запроса прошло больше интервала, ждать нечего."""
    clock = {"now": 100.0}
    slept: list[float] = []

    def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        clock["now"] += seconds

    limiter = RateLimiter(delay_seconds=1.0, _sleep=fake_sleep)
    limiter._now = lambda: clock["now"]  # type: ignore[method-assign]

    limiter.wait()
    clock["now"] += 5.0
    limiter.wait()

    assert slept == []
