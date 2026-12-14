"""Определяет, какие сайты и сетевые адреса разрешено открывать."""

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

ALLOWED_SCHEMES = frozenset({"http", "https"})
SECURE_SCHEMES = frozenset({"https"})
STRICT_PORTS = frozenset({80, 443})


ALWAYS_BLOCKED_NETWORKS = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("::ffff:169.254.169.254/128"),
)
CLOUD_METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata"})

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class PolicyViolation(ValueError):
    """Адрес нарушает сетевую политику; запрос выполнять нельзя."""


@dataclass(frozen=True)
class Target:
    """Разобранный адрес: схема, хост, порт и признак демо-хоста."""

    url: str
    scheme: str
    host: str
    port: int | None
    is_demo: bool

    @property
    def is_ip_literal(self) -> bool:
        """Проверяет, указан ли в адресе числовой сетевой адрес вместо имени сайта."""
        return _as_ip(self.host) is not None


def _as_ip(host: str) -> IPAddress | None:
    """Возвращает IP, если хост — литеральный адрес, иначе None."""
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def normalize_host(raw_host: str) -> str:
    """Приводит имя хоста к сравнимому виду: нижний регистр, без точки на конце, punycode."""
    host = raw_host.strip().lower().rstrip(".")
    if not host:
        raise PolicyViolation("в URL нет хоста")
    if _as_ip(host) is not None:
        return host
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise PolicyViolation(f"хост {raw_host!r} не приводится к ASCII-имени") from exc


def parse_target(url: str, *, demo_hosts: frozenset[str], strict: bool) -> Target:
    """Разбирает URL по политике режима: схема, порт, учётные данные, демо-allowlist."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise PolicyViolation(f"схема {scheme!r} запрещена")
    if parts.username or parts.password:
        raise PolicyViolation("учётные данные в URL запрещены")
    if strict and scheme not in SECURE_SCHEMES:
        raise PolicyViolation("в строгом режиме разрешён только https")

    host = normalize_host(parts.hostname or "")
    if host in CLOUD_METADATA_HOSTS:
        raise PolicyViolation(f"хост {host!r} — metadata-эндпоинт облака")

    try:
        port = parts.port
    except ValueError as exc:
        raise PolicyViolation(f"некорректный порт в URL {url!r}") from exc
    if strict and port is not None and port not in STRICT_PORTS:
        raise PolicyViolation(f"порт {port} запрещён: разрешены только 80 и 443")

    return Target(url=url, scheme=scheme, host=host, port=port, is_demo=host in demo_hosts)


def check_ip(address: str | IPAddress, *, is_demo: bool) -> IPAddress:
    """Проверяет IP после резолва. Демо-хост снимает запрет только с приватных адресов."""
    try:
        ip = ipaddress.ip_address(address) if isinstance(address, str) else address
    except ValueError as exc:
        raise PolicyViolation(f"{address!r} не является IP-адресом") from exc

    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    
    
    if any(ip in network for network in ALWAYS_BLOCKED_NETWORKS):
        raise PolicyViolation(f"адрес {ip} ведёт в link-local или metadata-диапазон")
    if ip.is_multicast or ip.is_unspecified:
        raise PolicyViolation(f"адрес {ip} — multicast или нулевой")

    if is_demo:
        return ip
    if not ip.is_global:
        raise PolicyViolation(f"адрес {ip} не публичный: private, loopback или reserved запрещены")
    return ip
