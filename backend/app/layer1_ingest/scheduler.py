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
from app.layer1_ingest.parsers import html_press_center, rss
from app.layer1_ingest.sources import load_sources

log = structlog.get_logger()

PARSERS = {
    "rss": rss.fetch_recent,
    "html_press_center": html_press_center.fetch_recent,
}
PIPELINE_INTERVAL_MINUTES = 5


async def run_pipeline() -> None:
    from app.layer2_extract.gigachat_client import GigaChatClient
    from app.layer2_extract.pipeline import process_pending

    await process_pending(GigaChatClient())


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

    if settings.gigachat_credentials:
        scheduler.add_job(
            run_pipeline,
            trigger="interval",
            minutes=PIPELINE_INTERVAL_MINUTES,
            id="layer2_pipeline",
            max_instances=1,
            coalesce=True,
        )
        log.info("pipeline_scheduled", interval_minutes=PIPELINE_INTERVAL_MINUTES)
    else:
        log.warning("pipeline_disabled_no_gigachat_credentials")

    scheduler.add_job(
        _run_strategic,
        trigger="interval",
        minutes=settings.strategic_run_interval_minutes,
        id="strategic_analysis",
        max_instances=1,
        coalesce=True,
    )
    log.info(
        "strategic_analysis_scheduled",
        interval_minutes=settings.strategic_run_interval_minutes,
    )
    return scheduler


async def _run_strategic() -> None:
    from app.layer4_analytics.strategic_runner import run_strategic_analysis

    await run_strategic_analysis()
