"""Сохранение RawDocument в PostgreSQL с дедупликацией по url_hash."""

from datetime import UTC

import structlog
from sqlalchemy import text

from app.layer1_ingest.models import RawDocument
from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()

_INSERT = text(
    """
    INSERT INTO raw_documents
      (source_id, source_type, url, url_hash, date_published, date_fetched,
       title, raw_text)
    VALUES
      (:source_id, :source_type, :url, :url_hash, :date_published, :date_fetched,
       :title, :raw_text)
    ON CONFLICT (url_hash) DO NOTHING
    """
)


async def save_documents(documents: list[RawDocument]) -> int:
    """Возвращает число реально вставленных (новых) документов."""
    if not documents:
        return 0
    inserted = 0
    async with postgres_client.engine.begin() as conn:
        for doc in documents:
            params = doc.model_dump()
            # Колонка TIMESTAMP без таймзоны — приводим aware-UTC к naive
            params["date_fetched"] = doc.date_fetched.astimezone(UTC).replace(tzinfo=None)
            result = await conn.execute(_INSERT, params)
            inserted += result.rowcount
    log.info("documents_saved", total=len(documents), new=inserted)
    return inserted
