"""Тесты адреса подключения и загрузчика: пиннинг, редиректы, лимиты."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.crawling.dns import Resolver
from app.crawling.fetcher import FetchError, FetchLimits, fetch_page
from app.crawling.policies import PolicyViolation
from app.crawling.url_safety import ensure_safe

DEMO = frozenset({"demo-sites", "shop.local"})
PUBLIC = ["93.184.216.34"]


def resolver_returning(addresses: list[str]) -> Resolver:
    """Резолвер, который всегда отвечает одним и тем же списком адресов."""

    def resolve(host: str) -> list[str]:
        return addresses

    return resolve


class _Handler(BaseHTTPRequestHandler):
    """Мини-сервер: проверяет, что пиннинг передал Host, отдаёт редирект и большое тело."""

    def do_GET(self) -> None:  # noqa: N802 — имя задано базовым классом
        if self.path == "/to-metadata":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()
            return
        if self.path == "/loop":
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.end_headers()
            return
        if self.path == "/big":
            body = b"y" * 50_000
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = f"host={self.headers.get('Host')}".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        """Молча: вывод сервера в тестах не нужен."""


@pytest.fixture
def server_port() -> Iterator[int]:
    """Порт локального HTTP-сервера: запросы идут по имени shop.local, соединение — на 127.0.0.1."""
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_port
    httpd.shutdown()
    httpd.server_close()


def test_pinned_url_replaces_host_with_ip() -> None:
    target = ensure_safe(
        "https://shop.example/catalog?page=2",
        demo_hosts=frozenset(),
        strict=False,
        resolver=resolver_returning(PUBLIC),
    )
    assert target.pinned_url("https://shop.example/catalog?page=2") == (
        "https://93.184.216.34:443/catalog?page=2"
    )


def test_authority_keeps_name_and_hides_default_port() -> None:
    target = ensure_safe(
        "https://shop.example/",
        demo_hosts=frozenset(),
        strict=False,
        resolver=resolver_returning(PUBLIC),
    )
    assert target.authority == "shop.example"
    assert target.host == "shop.example"
    assert target.port == 443


def test_private_resolution_blocks_whole_request() -> None:
    with pytest.raises(PolicyViolation, match="не публичный"):
        ensure_safe(
            "http://shop.example/",
            demo_hosts=frozenset(),
            strict=False,
            resolver=resolver_returning(["93.184.216.34", "10.0.0.5"]),
        )


def test_demo_host_may_resolve_to_private() -> None:
    target = ensure_safe(
        "http://demo-sites/index.html",
        demo_hosts=DEMO,
        strict=False,
        resolver=resolver_returning(["172.18.0.4"]),
    )
    assert target.ip == "172.18.0.4"
    assert target.is_demo is True


def test_demo_host_cannot_resolve_to_metadata() -> None:
    with pytest.raises(PolicyViolation, match="link-local"):
        ensure_safe(
            "http://demo-sites/",
            demo_hosts=DEMO,
            strict=False,
            resolver=resolver_returning(["169.254.169.254"]),
        )


def test_ipv4_is_preferred_over_ipv6() -> None:
    target = ensure_safe(
        "http://demo-sites/",
        demo_hosts=DEMO,
        strict=False,
        resolver=resolver_returning(["2001:db8::1", "172.18.0.4"]),
    )
    assert target.ip == "172.18.0.4"


def test_literal_ip_needs_no_resolution() -> None:
    def exploding_resolver(host: str) -> list[str]:
        raise AssertionError(f"резолвер не должен вызываться для {host}")

    target = ensure_safe(
        "http://93.184.216.34:8080/x",
        demo_hosts=frozenset(),
        strict=False,
        resolver=exploding_resolver,
    )
    assert target.ip == "93.184.216.34"
    assert target.port == 8080


def test_strict_mode_rejects_http_before_dns() -> None:
    def exploding_resolver(host: str) -> list[str]:
        raise AssertionError("до DNS дело доходить не должно")

    with pytest.raises(PolicyViolation, match="только https"):
        ensure_safe(
            "http://shop.example/",
            demo_hosts=frozenset(),
            strict=True,
            resolver=exploding_resolver,
        )


def test_pinning_sends_original_host_header(server_port: int) -> None:
    """Соединение идёт на IP, но сервер видит имя из Host — виртуальный хост работает."""
    page = fetch_page(
        f"http://shop.local:{server_port}/index.html",
        demo_hosts=DEMO,
        strict=False,
        resolver=resolver_returning(["127.0.0.1"]),
    )
    assert page.status_code == 200
    assert "host=shop.local" in page.text


def test_proxy_from_environment_does_not_bypass_pinning(
    server_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Запрос не должен уходить в прокси из окружения: иначе пиннинг IP и SSRF-защита теряют силу.

    Регресс с Proxyman: httpx по умолчанию читает прокси из переменных и системных настроек,
    соединение устанавливает прокси, а не мы, и проверенный адрес ничего не значит.
    """
    hits: list[str] = []

    class _Proxy(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 — имя задано базовым классом
            hits.append(self.path)
            self.send_response(502)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            """Молча: вывод прокси в тестах не нужен."""

    proxy = HTTPServer(("127.0.0.1", 0), _Proxy)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    try:
        # NO_PROXY пришлось бы исключением для localhost — снимаем, иначе проверка ничего не значит.
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        address = f"http://127.0.0.1:{proxy.server_port}"
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
            monkeypatch.setenv(name, address)

        page = fetch_page(
            f"http://shop.local:{server_port}/index.html",
            demo_hosts=DEMO,
            strict=False,
            resolver=resolver_returning(["127.0.0.1"]),
        )
    finally:
        proxy.shutdown()
        proxy.server_close()

    assert hits == [], f"запрос ушёл в прокси вместо проверенного IP: {hits}"
    assert page.status_code == 200
    assert "host=shop.local" in page.text


def test_redirect_to_metadata_is_blocked(server_port: int) -> None:
    """Редирект проверяется заново: с разрешённого хоста на metadata уйти нельзя."""
    with pytest.raises(PolicyViolation, match="link-local"):
        fetch_page(
            f"http://shop.local:{server_port}/to-metadata",
            demo_hosts=DEMO,
            strict=False,
            resolver=resolver_returning(["127.0.0.1"]),
        )


def test_redirect_loop_stops_at_limit(server_port: int) -> None:
    with pytest.raises(FetchError, match="слишком много редиректов"):
        fetch_page(
            f"http://shop.local:{server_port}/loop",
            demo_hosts=DEMO,
            strict=False,
            resolver=resolver_returning(["127.0.0.1"]),
            limits=FetchLimits(max_redirects=2),
        )


def test_response_size_limit(server_port: int) -> None:
    with pytest.raises(FetchError, match="больше"):
        fetch_page(
            f"http://shop.local:{server_port}/big",
            demo_hosts=DEMO,
            strict=False,
            resolver=resolver_returning(["127.0.0.1"]),
            limits=FetchLimits(max_bytes=10_000),
        )


def test_fetch_limits_are_positive() -> None:
    limits = FetchLimits()
    assert limits.max_bytes > 0
    assert limits.max_redirects >= 0
    assert "Radar" in limits.user_agent
