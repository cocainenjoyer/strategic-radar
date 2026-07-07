"""Планировщик Слоя 1 (T2.3): периодический опрос источников.

APScheduler вместо Celery — осознанное упрощение MVP (docs/ROADMAP.md).
Каждый enabled-источник опрашивается раз в fetch_interval_minutes;
новые документы ложатся в raw_documents с processed=false —
это и есть очередь для Слоя 2.
"""

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import settings
from app.layer1_ingest import repository
from app.layer1_ingest.models import SourceConfig
from app.layer1_ingest.parsers import rss
from app.layer1_ingest.sources import load_sources

log = structlog.get_logger()

PARSERS = {"rss": rss.fetch_recent}


async def poll_source(source: SourceConfig) -> None:
    try:
        documents = await PARSERS[source.parser](source)
        new = await repository.save_documents(documents)
        log.info("source_polled", source_id=source.id, fetched=len(documents), new=new)
    except Exception as exc:  # noqa: BLE001 — упавший источник не роняет планировщик
        log.error("source_poll_failed", source_id=source.id, error=str(exc))


def create_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=settings.scheduler_timezone)
    for source in load_sources():
        if source.parser not in PARSERS:
            log.warning(
                "parser_not_implemented", source_id=source.id, parser=source.parser
            )
            continue
        scheduler.add_job(
            poll_source,
            trigger="interval",
            minutes=source.fetch_interval_minutes,
            args=[source],
            id=f"poll_{source.id}",
            max_instances=1,
            coalesce=True,
        )
        log.info(
            "source_scheduled",
            source_id=source.id,
            interval_minutes=source.fetch_interval_minutes,
        )
    return scheduler
