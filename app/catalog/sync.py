"""Собирает товары со всех сайтов проекта и учитывает сбои каждого сайта."""

import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.catalog.ingest import IngestSummary, ingest_source
from app.catalog.matching import MatchSummary, match_project
from app.core.config import get_settings
from app.core.logging import get_logger
from app.crawling.discovery import discover
from app.crawling.fetcher import FetchError, FetchLimits
from app.crawling.policies import PolicyViolation
from app.crawling.url_safety import ensure_safe
from app.storage.models import Source
from app.storage.models.enums import CrawlJobStatus, CrawlJobType, SourceStatus
from app.storage.repositories import catalog as catalog_repo
from app.storage.repositories import crawl_jobs as jobs_repo
from app.storage.repositories import sources as sources_repo

log = get_logger("catalog.sync")


@dataclass
class SourceOutcome:
    """Итог по одному источнику: что собрано или почему не вышло."""

    source_id: uuid.UUID
    source_title: str
    source_role: str
    ok: bool
    pages_found: int = 0
    listings_created: int = 0
    listings_updated: int = 0
    snapshots_created: int = 0
    by_method: dict[str, int] = field(default_factory=dict)
    error: str | None = None


@dataclass
class ProjectSync:
    """Итог синхронизации проекта: по каждому источнику и общие счётчики."""

    project_id: uuid.UUID
    outcomes: list[SourceOutcome] = field(default_factory=list)
    matching: MatchSummary | None = None

    @property
    def failed_sources(self) -> int:
        """Считает, сколько сайтов не удалось обработать."""
        return sum(1 for outcome in self.outcomes if not outcome.ok)

    @property
    def total_listings(self) -> int:
        """Считает количество товаров, найденных на сайтах проекта."""
        return sum(o.listings_created + o.listings_updated for o in self.outcomes)


def _role(source: Source) -> str:
    """Своя точка или конкурент: та же градация, что в каталоге."""
    return "own" if source.source_type.value == "own_store" else "competitor"


def sync_source(
    db: Session, *, project_id: uuid.UUID, source: Source
) -> SourceOutcome:
    """Обход и сбор одного источника. Ошибка возвращается в итог, а не бросается наружу."""
    outcome = SourceOutcome(
        source_id=source.id, source_title=source.display_name, source_role=_role(source), ok=False
    )
    if not source.base_url:
        outcome.error = "у источника нет base_url"
        return outcome

    settings = get_settings()
    try:
        ensure_safe(
            source.base_url, demo_hosts=settings.demo_hosts, strict=settings.strict_network
        )
    except PolicyViolation as exc:
        outcome.error = f"адрес отклонён: {exc}"
        return outcome

    job = jobs_repo.create_job(db, source_id=source.id, job_type=CrawlJobType.FULL_CRAWL)
    limits = FetchLimits(
        timeout_seconds=settings.crawl_timeout_seconds,
        max_bytes=settings.crawl_max_response_bytes,
        max_redirects=settings.crawl_max_redirects,
        user_agent=settings.crawl_user_agent,
        retries=settings.crawl_retries,
        backoff_seconds=settings.crawl_backoff_seconds,
    )
    rate_limit = (
        float(source.rate_limit_seconds)
        if source.rate_limit_seconds is not None
        else settings.crawl_delay_seconds
    )

    try:
        report = discover(
            source.base_url,
            demo_hosts=settings.demo_hosts,
            strict=settings.strict_network,
            limits=limits,
            max_pages=settings.crawl_max_pages,
            max_depth=settings.crawl_max_depth,
            max_sitemaps=settings.crawl_max_sitemaps,
            path_scope=source.path_scope,
            rate_limit_seconds=rate_limit,
        )
    except (PolicyViolation, FetchError, ValueError) as exc:
        outcome.error = f"обход не удался: {exc}"
        log.warning(
            "sync discovery failed",
            extra={
                "source_id": str(source.id),
                "base_url": source.base_url,
                "error": str(exc)[:200],
            },
        )
        jobs_repo.finish_job(
            db, job, status=CrawlJobStatus.FAILED, error_summary=outcome.error
        )
        return outcome

    outcome.pages_found = len(report.product_urls)
    urls = report.product_urls or [source.base_url]
    summary: IngestSummary = ingest_source(db, project_id=project_id, source=source, urls=urls)

    outcome.ok = True
    outcome.listings_created = summary.listings_created
    outcome.listings_updated = summary.listings_updated
    outcome.snapshots_created = summary.snapshots_created
    outcome.by_method = dict(summary.by_method)
    if summary.errors:
        
        outcome.error = f"страниц с ошибкой: {len(summary.errors)}"
        log.warning(
            "sync partial",
            extra={
                "source_id": str(source.id),
                "pages_failed": len(summary.errors),
                "first_error": summary.errors[0][:200],
            },
        )

    jobs_repo.finish_job(
        db,
        job,
        status=CrawlJobStatus.COMPLETED if not summary.errors else CrawlJobStatus.FAILED,
        pages_discovered=len(report.product_urls) + len(report.category_urls),
        pages_fetched=summary.pages_fetched,
        pages_failed=len(summary.errors) + len(report.errors),
        products_extracted=summary.listings_seen,
        error_summary="; ".join([*report.errors, *summary.errors][:3]) or None,
    )
    return outcome


def sync_project(db: Session, *, project_id: uuid.UUID) -> ProjectSync:
    """Собирает все активные источники проекта по очереди.

    Каждый источник обрабатывается отдельно: исключение или отказ внутри одного
    не мешает собрать остальные — иначе один недоступный конкурент ломал бы весь отчёт.
    """
    result = ProjectSync(project_id=project_id)
    sources = [
        source
        for source in sources_repo.list_sources(db, project_id)
        if source.status is not SourceStatus.ARCHIVED
    ]
    for source in sources:
        try:
            result.outcomes.append(sync_source(db, project_id=project_id, source=source))
        except Exception as exc:  
            db.rollback()
            log.error(
                "sync source crashed",
                extra={"source_id": str(source.id), "error": f"{type(exc).__name__}: {exc}"[:300]},
            )
            result.outcomes.append(
                SourceOutcome(
                    source_id=source.id,
                    source_title=source.display_name,
                    source_role=_role(source),
                    ok=False,
                    error=f"непредвиденная ошибка: {type(exc).__name__}: {exc}",
                )
            )

    
    try:
        result.matching = match_project(db, project_id=project_id)
    except Exception as exc:  
        db.rollback()
        log.error(
            "matching crashed",
            extra={"project_id": str(project_id), "error": str(exc)[:300]},
        )
        result.matching = MatchSummary()
        result.matching.error = f"{type(exc).__name__}: {exc}"
    return result


def source_health(db: Session, project_id: uuid.UUID) -> list[dict[str, object]]:
    """Мониторинг источников: сколько карточек, когда последний успех и последняя ошибка."""
    rows: list[dict[str, object]] = []
    for source in sources_repo.list_sources(db, project_id):
        last_job = jobs_repo.list_jobs(db, source.id, limit=1)
        listings = len(catalog_repo.list_catalog(db, project_id, source_id=source.id, limit=1000))
        rows.append(
            {
                "source_id": source.id,
                "source_title": source.display_name,
                "source_role": _role(source),
                "status": source.status.value,
                "base_url": source.base_url,
                "path_scope": source.path_scope,
                "listings": listings,
                "last_sync_at": source.last_successful_sync_at,
                "last_job_status": last_job[0].status.value if last_job else None,
                "last_error": last_job[0].error_summary if last_job else None,
            }
        )
    return rows
