"""Повтор запроса при сетевом сбое и 5xx: 4xx не повторяется."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.crawling.fetcher import FetchLimits, fetch_page

DEMO = frozenset({"demo-sites", "shop.local"})


class _FlakyHandler(BaseHTTPRequestHandler):
    """Отдаёт 503 первые N раз, потом 200; считает число запросов."""

    hits: dict[str, int] = {}
    fail_times = 1

    def do_GET(self) -> None:  # noqa: N802 — имя задано базовым классом
        path = self.path
        _FlakyHandler.hits[path] = _FlakyHandler.hits.get(path, 0) + 1
        if path == "/flaky" and _FlakyHandler.hits[path] <= _FlakyHandler.fail_times:
            self.send_response(503)
            self.end_headers()
            return
        if path == "/missing":
            self.send_response(404)
            self.end_headers()
            return
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        """Молча: вывод сервера в тестах не нужен."""


@pytest.fixture
def flaky_server() -> Iterator[int]:
    _FlakyHandler.hits = {}
    _FlakyHandler.fail_times = 1
    httpd = HTTPServer(("127.0.0.1", 0), _FlakyHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_port
    httpd.shutdown()
    httpd.server_close()


def _limits(retries: int) -> FetchLimits:
    """Лимиты с нулевой паузой: тест не должен спать в backoff."""
    return FetchLimits(retries=retries, backoff_seconds=0.0, timeout_seconds=5.0)


def _resolver(host: str) -> list[str]:
    """Локальный сервер слушает 127.0.0.1; имя shop.local в системе не резолвится."""
    return ["127.0.0.1"]


def test_retries_transient_5xx_and_succeeds(flaky_server: int) -> None:
    url = f"http://shop.local:{flaky_server}/flaky"

    page = fetch_page(
        url, demo_hosts=DEMO, strict=False, limits=_limits(retries=1), resolver=_resolver
    )

    assert page.status_code == 200
    assert _FlakyHandler.hits["/flaky"] == 2


def test_stops_retrying_and_returns_last_status(flaky_server: int) -> None:
    _FlakyHandler.fail_times = 10
    url = f"http://shop.local:{flaky_server}/flaky"

    page = fetch_page(
        url, demo_hosts=DEMO, strict=False, limits=_limits(retries=1), resolver=_resolver
    )

    # Бюджет повторов исчерпан — возвращается последний ответ, а не бесконечные запросы.
    # Вызывающий видит 503 и пишет страницу в ошибки, как и при первом отказе.
    assert page.status_code == 503
    assert _FlakyHandler.hits["/flaky"] == 2


def test_404_is_not_retried(flaky_server: int) -> None:
    url = f"http://shop.local:{flaky_server}/missing"

    page = fetch_page(
        url, demo_hosts=DEMO, strict=False, limits=_limits(retries=3), resolver=_resolver
    )

    assert page.status_code == 404
    assert _FlakyHandler.hits["/missing"] == 1
