"""Собирает с сайта карточки товаров и сохраняет найденные цены."""

import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.crawling.extractors.extract import PageExtraction, extract_page
from app.crawling.fetcher import FetchError, fetch_page
from app.crawling.policies import PolicyViolation
from app.storage.models import Source
from app.storage.repositories import catalog as repo

SITEMAP_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")


@dataclass
class IngestSummary:
    """Итог сбора данных с одного сайта."""

    pages_requested: int = 0
    pages_fetched: int = 0
    pages_with_markup: int = 0
    pages_without_markup: int = 0
    listings_seen: int = 0
    listings_created: int = 0
    listings_updated: int = 0
    snapshots_created: int = 0
    by_method: dict[str, int] = field(default_factory=dict)
    extractor_versions: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def sitemap_urls(base_url: str, *, demo_hosts: frozenset[str], strict: bool) -> list[str]:
    """Список страниц из sitemap.xml. Полноценный discovery — этап 3."""
    page = fetch_page(f"{base_url.rstrip('/')}/sitemap.xml", demo_hosts=demo_hosts, strict=strict)
    return [loc for loc in SITEMAP_LOC.findall(page.text) if "/index.html" not in loc]


def _count_page(summary: IngestSummary, extraction: PageExtraction) -> None:
    """Раскладывает страницу по счётчикам: способ, версия экстрактора, ошибки разбора."""
    if extraction.has_products:
        summary.pages_with_markup += 1
        name = extraction.method.value
        summary.by_method[name] = summary.by_method.get(name, 0) + 1
        summary.extractor_versions[name] = extraction.extractor_version or ""
    else:
        
        summary.pages_without_markup += 1
    summary.errors.extend(f"{extraction.page_url}: {line}" for line in extraction.errors)


def ingest_source(
    db: Session,
    *,
    project_id: uuid.UUID,
    source: Source,
    urls: list[str] | None = None,
) -> IngestSummary:
    """Обходит страницы источника и записывает всё, что удалось извлечь."""
    settings = get_settings()
    demo_hosts = settings.demo_hosts
    strict = settings.strict_network
    summary = IngestSummary()

    if source.base_url is None:
        summary.errors.append("у источника нет base_url")
        return summary

    try:
        targets = urls or sitemap_urls(source.base_url, demo_hosts=demo_hosts, strict=strict)
    except (PolicyViolation, FetchError) as exc:
        summary.errors.append(f"sitemap недоступен: {exc}")
        return summary

    summary.pages_requested = len(targets)
    for url in targets:
        try:
            page = fetch_page(url, demo_hosts=demo_hosts, strict=strict)
        except (PolicyViolation, FetchError) as exc:
            summary.errors.append(f"{url}: {exc}")
            continue
        if page.status_code != 200:
            summary.errors.append(f"{url}: HTTP {page.status_code}")
            continue

        summary.pages_fetched += 1
        extraction = extract_page(page.text, page.url)
        repo.upsert_raw_page(
            db,
            source_id=source.id,
            url=page.url,
            status_code=page.status_code,
            content_type=page.content_type,
            content_hash=page.content_hash,
            extractor_version=extraction.extractor_version,
        )
        _count_page(summary, extraction)

        for item in extraction.products:
            summary.listings_seen += 1
            listing, created = repo.upsert_listing(db, source_id=source.id, product=item)
            if created:
                summary.listings_created += 1
            else:
                summary.listings_updated += 1
            _, snapshot_created = repo.add_offer_snapshot(
                db,
                listing=listing,
                price=item.price,
                currency=item.currency,
                availability=item.availability,
                production_time_days=item.production_time_days,
                source_url=item.product_url,
                price_type=item.price_type,
                original_price=item.original_price,
                raw_price_text=item.price_text,
            )
            if snapshot_created:
                summary.snapshots_created += 1

    source.last_successful_sync_at = datetime.now(UTC)
    db.commit()
    return summary
