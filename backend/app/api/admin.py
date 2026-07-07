"""Админ-эндпоинты (docs/API.md, раздел «Админка»)."""

from datetime import datetime

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text

from app.layer1_ingest.sources import load_sources
from app.layer2_extract.usage import usage_summary
from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client

router = APIRouter(prefix="/api/admin", tags=["admin"])


class UsageRow(BaseModel):
    operation: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    avg_latency_sec: float | None
    has_estimates: bool  # true — среди записей есть оценки, а не только данные API
    errors: int


class UsageResponse(BaseModel):
    days: int
    items: list[UsageRow]
    total_tokens: int


@router.get("/llm-usage", response_model=UsageResponse)
async def llm_usage(days: int = Query(default=7, ge=1, le=365)) -> UsageResponse:
    rows = await usage_summary(days=days)
    items = [UsageRow(**row) for row in rows]
    return UsageResponse(
        days=days,
        items=items,
        total_tokens=sum(r.total_tokens for r in items),
    )


class SourceHealth(BaseModel):
    id: str
    name: str
    enabled: bool
    status: str  # healthy | stale | no_documents | disabled
    fetch_interval_minutes: int
    last_success_at: datetime | None
    docs_last_24h: int
    docs_total: int


class SourcesHealthResponse(BaseModel):
    items: list[SourceHealth]


_SOURCE_STATS = text(
    """
    SELECT source_id,
           max(date_fetched) AS last_fetched,
           count(*) FILTER (WHERE date_fetched >= NOW() - interval '24 hours')
             AS docs_last_24h,
           count(*) AS docs_total
    FROM raw_documents GROUP BY source_id
    """
)


@router.get("/sources/health", response_model=SourcesHealthResponse)
async def sources_health() -> SourcesHealthResponse:
    async with postgres_client.engine.connect() as conn:
        stats = {
            row["source_id"]: dict(row)
            for row in (await conn.execute(_SOURCE_STATS)).mappings().all()
        }
    items = []
    now = datetime.now()
    for source in load_sources(only_enabled=False):
        stat = stats.get(source.id)
        if not source.enabled:
            status = "disabled"
        elif stat is None:
            status = "no_documents"
        else:
            # healthy: последний успешный опрос не старше трёх интервалов
            age_minutes = (now - stat["last_fetched"]).total_seconds() / 60
            status = "healthy" if age_minutes <= 3 * source.fetch_interval_minutes else "stale"
        items.append(
            SourceHealth(
                id=source.id,
                name=source.name,
                enabled=source.enabled,
                status=status,
                fetch_interval_minutes=source.fetch_interval_minutes,
                last_success_at=stat["last_fetched"] if stat else None,
                docs_last_24h=stat["docs_last_24h"] if stat else 0,
                docs_total=stat["docs_total"] if stat else 0,
            )
        )
    return SourcesHealthResponse(items=items)


class SystemStats(BaseModel):
    raw_documents_total: int
    raw_documents_last_24h: int
    documents_pending: int
    documents_failed: int
    extraction_success_rate: float | None
    signals_in_graph: int
    goals_in_graph: int
    recommendations_today: int
    briefings_this_week: int
    average_extraction_latency_sec: float | None


_DOC_STATS = text(
    """
    SELECT count(*) AS total,
           count(*) FILTER (WHERE date_fetched >= NOW() - interval '24 hours') AS last_24h,
           count(*) FILTER (WHERE NOT processed AND processing_error IS NULL) AS pending,
           count(*) FILTER (WHERE processing_error IS NOT NULL) AS failed,
           count(*) FILTER (WHERE processed) AS processed
    FROM raw_documents
    """
)

_REC_TODAY = text(
    "SELECT count(*) FROM recommendations WHERE created_at >= date_trunc('day', NOW())"
)
_BRIEF_WEEK = text(
    "SELECT count(*) FROM strategic_briefings WHERE created_at >= NOW() - interval '7 days'"
)
_EXTRACT_LATENCY = text(
    """
    SELECT avg(latency_sec) FROM llm_usage
    WHERE operation = 'extract' AND error IS NULL AND NOT is_estimate
      AND called_at >= NOW() - interval '7 days'
    """
)


@router.get("/stats", response_model=SystemStats)
async def stats() -> SystemStats:
    async with postgres_client.engine.connect() as conn:
        docs = (await conn.execute(_DOC_STATS)).mappings().one()
        recommendations_today = (await conn.execute(_REC_TODAY)).scalar_one()
        briefings_week = (await conn.execute(_BRIEF_WEEK)).scalar_one()
        latency = (await conn.execute(_EXTRACT_LATENCY)).scalar_one()
    signals = await neo4j_client.execute_read("MATCH (s:Signal) RETURN count(s) AS n")
    goals = await neo4j_client.execute_read("MATCH (g:Goal) RETURN count(g) AS n")

    attempted = docs["processed"] + docs["failed"]
    return SystemStats(
        raw_documents_total=docs["total"],
        raw_documents_last_24h=docs["last_24h"],
        documents_pending=docs["pending"],
        documents_failed=docs["failed"],
        extraction_success_rate=(
            round(docs["processed"] / attempted, 3) if attempted else None
        ),
        signals_in_graph=signals[0]["n"],
        goals_in_graph=goals[0]["n"],
        recommendations_today=int(recommendations_today),
        briefings_this_week=int(briefings_week),
        average_extraction_latency_sec=(
            round(float(latency), 2) if latency is not None else None
        ),
    )
