"""Загружает отзывы, удаляет личные данные и сохраняет их."""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.ingest import sitemap_urls
from app.core.config import get_settings
from app.core.llm import LlmClient, StubLlm
from app.crawling.extractors.reviews import EXTRACTOR_VERSION, extract_reviews
from app.crawling.fetcher import FetchError, fetch_page
from app.crawling.policies import PolicyViolation
from app.reviews.aspects import classify_review, classify_with_llm
from app.reviews.sanitize import injection_flags, is_storable, mask_review
from app.reviews.schema import ReviewRecord
from app.storage.models import ProductListing, Source
from app.storage.repositories import reviews as reviews_repo


@dataclass
class ReviewIngestSummary:
    """Итог загрузки отзывов с одного сайта."""

    pages_fetched: int = 0
    pages_with_reviews: int = 0
    reviews_seen: int = 0
    reviews_created: int = 0
    reviews_updated: int = 0
    insights: int = 0
    untrusted_reviews: int = 0
    by_method: dict[str, int] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    extractor_version: str = EXTRACTOR_VERSION
    classifier: str = "rule"


def _listing_index(db: Session, source_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """Адрес карточки → её id: отзыв привязывается к товару по адресу страницы."""
    index: dict[str, uuid.UUID] = {}
    for listing in db.scalars(
        select(ProductListing).where(ProductListing.source_id == source_id)
    ):
        index[listing.product_url.split("#")[0]] = listing.id
    return index


def ingest_reviews(
    db: Session,
    *,
    project_id: uuid.UUID,
    source: Source,
    urls: list[str] | None = None,
    llm: LlmClient | None = None,
    synthetic: bool = True,
) -> ReviewIngestSummary:
    """Собирает отзывы источника: те же страницы, что и каталог, плюс разметка аспектов."""
    settings = get_settings()
    summary = ReviewIngestSummary()
    client = llm or StubLlm()
    summary.classifier = "llm" if client.name != "stub" else "rule"

    if source.base_url is None:
        summary.errors.append("у источника нет base_url")
        return summary

    try:
        targets = urls or sitemap_urls(
            source.base_url, demo_hosts=settings.demo_hosts, strict=settings.strict_network
        )
    except (PolicyViolation, FetchError) as exc:
        summary.errors.append(f"sitemap недоступен: {exc}")
        return summary

    listings = _listing_index(db, source.id)
    batch: list[ReviewRecord] = []
    for url in targets:
        try:
            page = fetch_page(url, demo_hosts=settings.demo_hosts, strict=settings.strict_network)
        except (PolicyViolation, FetchError) as exc:
            summary.errors.append(f"{url}: {exc}")
            continue
        if page.status_code != 200:
            summary.errors.append(f"{url}: HTTP {page.status_code}")
            continue
        summary.pages_fetched += 1

        extracted = extract_reviews(page.text, page.url)
        if not extracted:
            continue
        summary.pages_with_reviews += 1
        listing_id = listings.get(page.url.split("#")[0])

        for review in extracted:
            summary.reviews_seen += 1
            summary.by_method[review.method] = summary.by_method.get(review.method, 0) + 1
            
            text, removed, _ = mask_review(review.text)
            if not is_storable(text, source_url=review.source_url, review_date=review.review_date):
                summary.skipped.append(
                    f"{review.external_review_id}: нет источника, даты или текста"
                )
                continue
            flags = injection_flags(text)
            if flags:
                summary.untrusted_reviews += 1
            extraction = (
                classify_with_llm(review.external_review_id, text, client)
                if summary.classifier == "llm"
                else classify_review(review.external_review_id, text)
            )
            batch.append(
                ReviewRecord(
                    external_review_id=review.external_review_id,
                    rating=review.rating,
                    text=text,
                    review_date=review.review_date,
                    source_url=review.source_url,
                    product_listing_id=listing_id,
                    pii_removed=removed,
                    untrusted_flags=flags,
                    aspects=extraction.aspects,
                )
            )

    result = reviews_repo.save_reviews(
        db, project_id=project_id, source=source, reviews=batch, synthetic=synthetic
    )
    summary.reviews_created = result.created
    summary.reviews_updated = result.updated
    summary.insights = result.insights
    summary.skipped.extend(result.skipped)
    return summary
