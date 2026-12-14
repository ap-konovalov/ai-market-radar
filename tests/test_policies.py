"""Тесты сетевой политики: схемы, хосты и диапазоны IP."""

import pytest

from app.crawling.policies import (
    PolicyViolation,
    check_ip,
    normalize_host,
    parse_target,
)

DEMO = frozenset({"demo-sites", "localhost", "127.0.0.1"})


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/catalog",
        "file:///etc/passwd",
        "gopher://example.com/",
        "javascript:alert(1)",
    ],
)
def test_forbidden_schemes(url: str) -> None:
    with pytest.raises(PolicyViolation, match="схема"):
        parse_target(url, demo_hosts=DEMO, strict=True)


def test_credentials_in_url_are_rejected() -> None:
    with pytest.raises(PolicyViolation, match="учётные данные"):
        parse_target("https://user:pass@example.com/", demo_hosts=DEMO, strict=False)


def test_strict_mode_requires_https_and_standard_port() -> None:
    with pytest.raises(PolicyViolation, match="только https"):
        parse_target("http://example.com/", demo_hosts=frozenset(), strict=True)
    with pytest.raises(PolicyViolation, match="порт"):
        parse_target("https://example.com:8888/", demo_hosts=frozenset(), strict=True)


def test_local_mode_allows_http_and_custom_port() -> None:
    target = parse_target("http://localhost:8081/shop", demo_hosts=DEMO, strict=False)
    assert target.host == "localhost"
    assert target.port == 8081
    assert target.is_demo is True
    assert target.is_ip_literal is False


def test_demo_host_must_match_exactly() -> None:
    target = parse_target("http://demo-sites./x", demo_hosts=DEMO, strict=False)
    assert target.host == "demo-sites"
    assert target.is_demo is True

    other = parse_target("http://demo-sites.evil.com/", demo_hosts=DEMO, strict=False)
    assert other.is_demo is False


def test_metadata_hosts_are_blocked_by_name() -> None:
    with pytest.raises(PolicyViolation, match="metadata"):
        parse_target(
            "http://metadata.google.internal/computeMetadata/v1/",
            demo_hosts=frozenset(),
            strict=False,
        )


def test_cyrillic_host_is_normalized_to_punycode() -> None:
    assert normalize_host("Магазин.РФ") == "xn--80aairftm.xn--p1ai"


def test_ip_literal_is_detected() -> None:
    assert parse_target("http://10.0.0.1/", demo_hosts=DEMO, strict=False).is_ip_literal


@pytest.mark.parametrize(
    "address", ["10.1.2.3", "192.168.0.1", "127.0.0.1", "0.0.0.0", "100.64.0.1"]
)
def test_private_addresses_blocked_in_strict_mode(address: str) -> None:
    with pytest.raises(PolicyViolation):
        check_ip(address, is_demo=False)


@pytest.mark.parametrize("address", ["10.1.2.3", "172.18.0.5", "127.0.0.1"])
def test_demo_host_may_use_private_addresses(address: str) -> None:
    assert str(check_ip(address, is_demo=True)) == address


def test_ipv4_mapped_loopback_is_unwrapped_for_demo() -> None:
    assert str(check_ip("::ffff:127.0.0.1", is_demo=True)) == "127.0.0.1"


@pytest.mark.parametrize("address", ["169.254.169.254", "fe80::1", "::ffff:169.254.169.254"])
def test_metadata_and_link_local_blocked_even_for_demo(address: str) -> None:
    with pytest.raises(PolicyViolation, match="link-local"):
        check_ip(address, is_demo=True)


def test_public_address_passes_strict_mode() -> None:
    assert str(check_ip("93.184.216.34", is_demo=False)) == "93.184.216.34"
