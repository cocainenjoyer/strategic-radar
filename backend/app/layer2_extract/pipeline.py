"""Конвейер Слоя 2: очередь raw_documents → LLM → граф.

process_pending() берёт необработанные документы (processed=false),
прогоняет извлечение и запись в граф; успех — processed=true,
ошибка — processing_error, документ не блокирует остальные.
"""

import structlog
from sqlalchemy import text

from app.layer1_ingest.models import RawDocument
from app.layer1_ingest.sources import load_sources
from app.layer2_extract.extractor import extract
from app.layer2_extract.gigachat_client import LLMClient
from app.layer2_extract.usage import BudgetExceededError, reset_run_budget
from app.layer3_graph.postgres_client import postgres_client
from app.layer3_graph.writer import write_extraction
from app.layer4_analytics.signal_validation import validate_and_flag
from app.layer4_analytics.tactical_scorer import score_signal
from app.layer5_recommend.recommender import generate_recommendation
from app.layer5_recommend.repository import save_recommendation

log = structlog.get_logger()

_SELECT_PENDING = text(
    """
    SELECT id, source_id, source_type, url, url_hash, title, raw_text,
           date_published, date_fetched
    FROM raw_documents
    WHERE processed = FALSE AND processing_error IS NULL
    ORDER BY date_fetched
    LIMIT :limit
    """
)

_MARK_OK = text("UPDATE raw_documents SET processed = TRUE WHERE id = :id")
_MARK_ERROR = text("UPDATE raw_documents SET processing_error = :error WHERE id = :id")


async def process_pending(llm: LLMClient, limit: int = 10) -> dict[str, int]:
    # Начало логического прогона — обнуляем пер-ран бюджет токенов.
    reset_run_budget()
    sources = {s.id: s for s in load_sources(only_enabled=False)}
    async with postgres_client.engine.connect() as conn:
        rows = (await conn.execute(_SELECT_PENDING, {"limit": limit})).mappings().all()

    counts = {"processed": 0, "failed": 0, "skipped_budget": 0}
    for row in rows:
        document = RawDocument(
            source_id=row["source_id"],
            source_type=row["source_type"],
            url=row["url"],
            url_hash=row["url_hash"],
            title=row["title"] or "",
            raw_text=row["raw_text"],
            date_published=row["date_published"],
        )
        source = sources.get(document.source_id)
        if source is None:
            await _mark_error(row["id"], f"источник {document.source_id} не в sources.yaml")
            counts["failed"] += 1
            continue
        try:
            extraction = await extract(document, llm)
            signal_id = await write_extraction(document, extraction, source)
            # A2: дедуп по (конкурент, продукт, тип, ISO-неделя) + отсев по
            # confidence — до агрегации в тайм-серии, не блокирует тактику.
            await validate_and_flag(signal_id)
            # Слой 4-5: скоринг и рекомендации по прошедшим порог угрозам
            for threat in await score_signal(signal_id):
                if threat.passed_threshold:
                    recommendation = await generate_recommendation(threat, llm)
                    await save_recommendation(threat, recommendation)
            async with postgres_client.engine.begin() as conn:
                await conn.execute(_MARK_OK, {"id": row["id"]})
            counts["processed"] += 1
        except BudgetExceededError as exc:
            # Бюджет исчерпан на извлечении — извлечение без LLM невозможно.
            # Документ НЕ помечаем ошибкой: дообработается в следующем прогоне
            # (после сброса пер-ран бюджета или повышения лимита). Останавливаем
            # батч — дальнейшие вызовы тоже упрутся в бюджет.
            log.warning("pipeline_stopped_budget", url=document.url, reason=str(exc))
            counts["skipped_budget"] = len(rows) - counts["processed"] - counts["failed"]
            break
        except Exception as exc:  # noqa: BLE001 — один документ не роняет очередь
            await _mark_error(row["id"], str(exc)[:1000])
            counts["failed"] += 1
    if rows:
        log.info("pipeline_batch_done", **counts)
    return counts


async def _mark_error(doc_id: object, error: str) -> None:
    async with postgres_client.engine.begin() as conn:
        await conn.execute(_MARK_ERROR, {"id": doc_id, "error": error})
