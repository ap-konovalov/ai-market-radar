"""Проверяет адрес сайта перед подключением к нему."""

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.crawling.dns import Resolver, resolve_host, system_resolver
from app.crawling.policies import Target, check_ip, parse_target

DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True)
class SafeTarget:
    """Адрес, к которому можно подключаться: проверенный IP плюс имя для TLS и Host."""

    url: str
    host: str
    port: int
    ip: str
    is_demo: bool

    @property
    def authority(self) -> str:
        """Возвращает проверенный адрес сайта с номером порта."""
        bracketed = f"[{self.host}]" if ":" in self.host else self.host
        if self.port == DEFAULT_PORTS.get(_scheme(self.url)):
            return bracketed
        return f"{bracketed}:{self.port}"

    def pinned_url(self, url: str) -> str:
        """Подставляет проверенный сетевой адрес вместо имени сайта."""
        bracketed = f"[{self.ip}]" if ":" in self.ip else self.ip
        parts = urlsplit(url)
        path = parts.path or "/"
        query = f"?{parts.query}" if parts.query else ""
        return f"{parts.scheme}://{bracketed}:{self.port}{path}{query}"


def _scheme(url: str) -> str:
    """Схема в нижнем регистре — ключ для таблицы портов по умолчанию."""
    return urlsplit(url).scheme.lower()


def _preferred(addresses: list[str]) -> str:
    """Первым выбирается IPv4: у части контейнерных сетей IPv6 объявлен, но не работает."""
    for address in addresses:
        if ipaddress.ip_address(address).version == 4:
            return address
    return addresses[0]


def ensure_safe(
    url: str,
    *,
    demo_hosts: frozenset[str],
    strict: bool,
    resolver: Resolver = system_resolver,
) -> SafeTarget:
    """Проверяет адрес и возвращает безопасный адрес для подключения."""
    target: Target = parse_target(url, demo_hosts=demo_hosts, strict=strict)

    if target.is_ip_literal:
        addresses = [target.host]
    else:
        addresses = resolve_host(target.host, resolver=resolver)
    checked = [str(check_ip(address, is_demo=target.is_demo)) for address in addresses]

    port = target.port or DEFAULT_PORTS[target.scheme]
    return SafeTarget(
        url=url,
        host=target.host,
        port=port,
        ip=_preferred(checked),
        is_demo=target.is_demo,
    )
