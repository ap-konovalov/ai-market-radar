"""Определяет основной адрес страницы товара."""

from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from app.crawling.discovery import canonicalize
from app.crawling.policies import normalize_host

LINK_SOURCE = 'link[rel="canonical"]'
OG_SOURCE = "meta[og:url]"
PAGE_SOURCE = "page-url"


MAX_HTML_CHARS = 200_000


@dataclass(frozen=True)
class CanonicalReading:
    """Выбранный адрес и откуда он взялся — источник попадает в field_sources."""

    url: str
    source: str


class _HeadLinks(HTMLParser):
    """Достаёт первый rel=canonical и первый og:url: повторные значения не перебивают первое."""

    def __init__(self) -> None:
        """Подготавливает сборщик основного адреса страницы."""
        super().__init__(convert_charrefs=True)
        self.canonical: str | None = None
        self.og_url: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Ищет основной адрес страницы в её тегах."""
        attributes = dict(attrs)
        if tag == "link" and self.canonical is None:
            rels = (attributes.get("rel") or "").lower().split()
            href = (attributes.get("href") or "").strip()
            if "canonical" in rels and href:
                self.canonical = href
        elif tag == "meta" and self.og_url is None:
            name = (attributes.get("property") or attributes.get("name") or "").lower()
            content = (attributes.get("content") or "").strip()
            if name == "og:url" and content:
                self.og_url = content


def _same_host(url: str, page_url: str) -> bool:
    """Чужой хост в canonical — не ошибка сайта, но и не повод доверять адресу."""
    page_host = normalize_host(urlsplit(page_url).hostname or "")
    return bool(page_host) and normalize_host(urlsplit(url).hostname or "") == page_host


def _resolve(raw: str | None, page_url: str) -> str | None:
    """Относительный адрес → абсолютный в том же виде, в каком его выдаёт discovery."""
    if not raw:
        return None
    absolute = urljoin(page_url, raw.strip())
    if urlsplit(absolute).scheme not in {"http", "https"}:
        return None
    if not _same_host(absolute, page_url):
        return None
    return canonicalize(absolute)


def read_canonical(html: str, page_url: str) -> CanonicalReading:
    """Порядок : canonical → og:url → адрес страницы. Возвращает всегда, не бросает."""
    parser = _HeadLinks()
    parser.feed(html[:MAX_HTML_CHARS])
    parser.close()
    for raw, source in ((parser.canonical, LINK_SOURCE), (parser.og_url, OG_SOURCE)):
        url = _resolve(raw, page_url)
        if url is not None:
            return CanonicalReading(url, source)
    return CanonicalReading(canonicalize(page_url), PAGE_SOURCE)
