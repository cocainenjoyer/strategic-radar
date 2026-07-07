"""Мониторинг потребления токенов GigaChat.

Каждый вызов LLM (чат, эмбеддинги) записывается в PostgreSQL llm_usage:
реальные значения из поля usage ответа API, либо оценка (is_estimate=true)
для dry-run без креденшелов. usage_summary() — агрегат для API и отчётов.
"""

import math
from typing import Any

import structlog
from sqlalchemy import text

from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()

# Эмпирика для русскоязычного текста в BPE-токенизаторах: ~3 символа на токен.
# Оценка сознательно консервативна (завышает расход — безопаснее для квоты).
# TODO: откалибровать по реальному tokens/count API после получения креденшелов.
CHARS_PER_TOKEN = 3.0


def estimate_tokens(prompt_text: str) -> int:
    return math.ceil(len(prompt_text) / CHARS_PER_TOKEN)


_INSERT = text(
    """
    INSERT INTO llm_usage
      (operation, model, prompt_tokens, completion_tokens, total_tokens,
       latency_sec, is_estimate, correlation_id, error)
    VALUES
      (:operation, :model, :prompt_tokens, :completion_tokens, :total_tokens,
       :latency_sec, :is_estimate, :correlation_id, :error)
    """
)


async def record_usage(
    operation: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int = 0,
    latency_sec: float | None = None,
    is_estimate: bool = False,
    correlation_id: str | None = None,
    error: str | None = None,
) -> None:
    total = prompt_tokens + completion_tokens
    try:
        async with postgres_client.engine.begin() as conn:
            await conn.execute(
                _INSERT,
                {
                    "operation": operation,
                    "model": model,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total,
                    "latency_sec": latency_sec,
                    "is_estimate": is_estimate,
                    "correlation_id": (correlation_id or "")[:256] or None,
                    "error": error,
                },
            )
    except Exception as exc:  # noqa: BLE001 — сбой мониторинга не роняет вызов LLM
        log.error("llm_usage_record_failed", error=str(exc))
        return
    log.info(
        "llm_usage",
        operation=operation,
        model=model,
        total_tokens=total,
        is_estimate=is_estimate,
    )


_SUMMARY = text(
    """
    SELECT operation,
           count(*) AS calls,
           sum(prompt_tokens) AS prompt_tokens,
           sum(completion_tokens) AS completion_tokens,
           sum(total_tokens) AS total_tokens,
           avg(latency_sec) AS avg_latency_sec,
           bool_or(is_estimate) AS has_estimates,
           count(*) FILTER (WHERE error IS NOT NULL) AS errors
    FROM llm_usage
    WHERE called_at >= NOW() - make_interval(days => :days)
    GROUP BY operation
    ORDER BY total_tokens DESC
    """
)


async def usage_summary(days: int = 7) -> list[dict[str, Any]]:
    async with postgres_client.engine.connect() as conn:
        rows = (await conn.execute(_SUMMARY, {"days": days})).mappings().all()
    return [dict(r) for r in rows]
