"""Готовит ссылки на демо-сайты для открытия в браузере."""

from urllib.parse import urlsplit, urlunsplit

DEMO_SITE_HOSTS = frozenset({"own-store", "competitor-a", "competitor-b", "competitor-c"})


def browser_url(url: str) -> str:
    """Заменяет внутренний адрес Docker на опубликованный адрес демо-сайта."""
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.netloc not in DEMO_SITE_HOSTS | {"demo-sites"}:
        return url
    path = parts.path
    if parts.netloc in DEMO_SITE_HOSTS:
        path = f"/{parts.netloc}{path}"
    return urlunsplit(("http", "localhost:8081", path, parts.query, parts.fragment))
