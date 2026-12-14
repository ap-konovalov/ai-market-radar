"""Находит отзывы на странице несколькими способами."""

import hashlib
import re
from dataclasses import dataclass
from datetime import date

from app.crawling.extractors.json_ld import _iter_nodes, _ScriptCollector
from app.crawling.extractors.microdata import _MicrodataParser, _to_node

EXTRACTOR_VERSION = "reviews-1"

REVIEW_TYPE = "Review"
ID_PREFIX = "review-"

META = re.compile(r"Оценка:\s*(\d)\s*из\s*5\s*·\s*(\d{4}-\d{2}-\d{2})")
ARTICLE = re.compile(
    r'<article[^>]*class="[^"]*review[^"]*"[^>]*id="(?P<id>[^"]+)"[^>]*>'
    r'(?P<body>.*?)</article>',
    re.DOTALL,
)
TEXT = re.compile(r'<p[^>]*class="[^"]*review-text[^"]*"[^>]*>(?P<text>.*?)</p>', re.DOTALL)
TAGS = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class ExtractedReview:
    """Один отзыв со страницы: что видно на странице и где он лежит."""

    external_review_id: str
    text: str
    review_date: date | None
    rating: int | None
    source_url: str
    method: str


def _clean(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.split()) or None


def _rating(value: object) -> int | None:
    """ratingValue бывает числом, строкой и объектом Rating; вне 1..5 не принимается."""
    if isinstance(value, dict):
        value = value.get("ratingValue")
    try:
        number = int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if 1 <= number <= 5 else None


def _date(value: object) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _anchor_id(element_id: str) -> str:
    """`review-rv-0042` → `rv-0042`: якорь нужен и в URL, и как внешний id."""
    if not element_id:
        return ""
    return element_id[len(ID_PREFIX) :] if element_id.startswith(ID_PREFIX) else element_id


def _hash_id(text: str) -> str:
    """Стабильный внешний id, когда разметка его не даёт: тот же текст — тот же отзыв."""
    return "h-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _source_url(url: object, page_url: str, identifier: str) -> str:
    """Адрес отзыва: URL из разметки с якорем, иначе страница + якорь.

    Без якоря источник не проверить: ссылка вела бы на страницу товара, а не на отзыв.
    """
    text = _clean(url)
    if text and "#" in text:
        return text
    return f"{page_url.split('#')[0]}#{ID_PREFIX}{identifier}"


def _find_reviews(nodes: object, sink: list[dict]) -> None:
    """Ищет Review в любом месте узлов: у Product он лежит в поле review."""
    if isinstance(nodes, list):
        for node in nodes:
            _find_reviews(node, sink)
        return
    if not isinstance(nodes, dict):
        return
    types = nodes.get("@type")
    type_list = types if isinstance(types, list) else [types]
    if any(str(item).rsplit("/", 1)[-1] == REVIEW_TYPE for item in type_list):
        sink.append(nodes)
        return
    for value in nodes.values():
        if isinstance(value, (list, dict)):
            _find_reviews(value, sink)


def _to_review(node: dict, page_url: str, method: str) -> ExtractedReview | None:
    """Узел Review → отзыв. Без текста и даты отзыв не сохраняется, поэтому None."""
    text = _clean(node.get("reviewBody")) or _clean(node.get("description"))
    day = _date(node.get("datePublished"))
    if not text or day is None:
        return None
    anchor = _clean(node.get("url")) or ""
    identifier = (
        _clean(node.get("identifier"))
        or _anchor_id(anchor.rsplit("#", 1)[-1] if "#" in anchor else "")
        or _hash_id(text)
    )
    return ExtractedReview(
        external_review_id=identifier,
        text=text,
        review_date=day,
        rating=_rating(node.get("reviewRating")),
        source_url=_source_url(node.get("url"), page_url, identifier),
        method=method,
    )


def _from_json_ld(html: str, page_url: str) -> list[ExtractedReview]:
    """Извлекает отзывы из структурированных данных страницы."""
    collector = _ScriptCollector()
    collector.feed(html)
    import json

    nodes: list[dict] = []
    for block in collector.blocks:
        try:
            nodes.extend(_iter_nodes(json.loads(block)))
        except json.JSONDecodeError:
            continue
    found: list[dict] = []
    _find_reviews(nodes, found)
    return [
        review
        for node in found
        if (review := _to_review(node, page_url, "json_ld")) is not None
    ]


def _from_microdata(html: str, page_url: str) -> list[ExtractedReview]:
    """Извлекает отзывы из микроразметки страницы."""
    parser = _MicrodataParser()
    parser.feed(html)
    parser.close()
    found: list[dict] = []
    _find_reviews([_to_node(root) for root in parser.roots], found)
    return [
        review
        for node in found
        if (review := _to_review(node, page_url, "microdata")) is not None
    ]


def _from_html(html: str, page_url: str) -> list[ExtractedReview]:
    """Видимый блок отзывов: последний вариант, когда разметки Review на странице нет."""
    reviews: list[ExtractedReview] = []
    for match in ARTICLE.finditer(html):
        body = match.group("body")
        text_match = TEXT.search(body)
        if text_match is None:
            continue
        text = " ".join(TAGS.sub(" ", text_match.group("text")).split())
        if not text:
            continue
        meta = META.search(body)
        identifier = _anchor_id(match.group("id")) or _hash_id(text)
        reviews.append(
            ExtractedReview(
                external_review_id=identifier,
                text=text,
                review_date=date.fromisoformat(meta.group(2)) if meta else None,
                rating=int(meta.group(1)) if meta else None,
                source_url=_source_url(None, page_url, identifier),
                method="html",
            )
        )
    return reviews


def extract_reviews(html: str, page_url: str) -> list[ExtractedReview]:
    """Ищет отзывы в структурированных данных, микроразметке и тексте страницы."""
    unique: dict[str, ExtractedReview] = {}
    for review in (
        *_from_json_ld(html, page_url),
        *_from_microdata(html, page_url),
        *_from_html(html, page_url),
    ):
        unique.setdefault(review.external_review_id, review)
    return list(unique.values())
