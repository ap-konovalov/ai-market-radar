"""Находит сетевые адреса сайта и позволяет подменить их при проверке кода."""

import socket
from collections.abc import Callable, Iterable

from app.crawling.policies import PolicyViolation, normalize_host

Resolver = Callable[[str], list[str]]


def system_resolver(host: str) -> list[str]:
    """Запрашивает у системы сетевые адреса сайта."""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise PolicyViolation(f"хост {host!r} не резолвится: {exc.strerror}") from exc
    return list(dict.fromkeys(info[4][0] for info in infos))


def resolve_host(host: str, *, resolver: Resolver = system_resolver) -> list[str]:
    """Приводит имя к ASCII и отдаёт непустой список IP.

    Пустой ответ — ошибка, а не «нет адреса»: иначе проверка списка прошла бы вхолостую.
    """
    normalized = normalize_host(host)
    addresses: Iterable[str] = resolver(normalized)
    unique = [address for address in dict.fromkeys(addresses) if address]
    if not unique:
        raise PolicyViolation(f"хост {normalized!r} не дал ни одного IP-адреса")
    return unique
