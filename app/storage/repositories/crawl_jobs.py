"""Записывает ход сбора данных и его результат."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.storage.models import CrawlJob
from app.storage.models.enums import CrawlJobStatus, CrawlJobType


def create_job(
    db: Session, *, source_id: uuid.UUID, job_type: CrawlJobType
) -> CrawlJob:
    """Регистрирует запуск сразу в статусе running: очереди задач у нас нет."""
    job = CrawlJob(
        source_id=source_id,
        job_type=job_type,
        status=CrawlJobStatus.RUNNING,
        started_at=datetime.now(UTC),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def finish_job(
    db: Session,
    job: CrawlJob,
    *,
    status: CrawlJobStatus,
    pages_discovered: int = 0,
    pages_fetched: int = 0,
    pages_failed: int = 0,
    products_extracted: int = 0,
    error_summary: str | None = None,
) -> CrawlJob:
    """Закрывает задачу и записывает счётчики; finished_at ставится всегда."""
    job.status = status
    job.finished_at = datetime.now(UTC)
    job.pages_discovered = pages_discovered
    job.pages_fetched = pages_fetched
    job.pages_failed = pages_failed
    job.products_extracted = products_extracted
    job.error_summary = error_summary
    db.commit()
    db.refresh(job)
    return job


def list_jobs(db: Session, source_id: uuid.UUID, limit: int = 20) -> list[CrawlJob]:
    """История обходов источника, новые сверху."""
    return list(
        db.scalars(
            select(CrawlJob)
            .where(CrawlJob.source_id == source_id)
            .order_by(CrawlJob.created_at.desc())
            .limit(limit)
        ).all()
    )
