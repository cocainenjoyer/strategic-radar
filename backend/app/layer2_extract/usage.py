"""Мониторинг и ограничение потребления токенов GigaChat.

Каждый вызов LLM (чат, эмбеддинги) записывается в PostgreSQL llm_usage:
реальные значения из поля usage ответа API, либо оценка (is_estimate=true)
для dry-run без креденшелов. usage_summary() — агрегат для API и отчётов.

Два бюджета (пороги в config.py, проверяются enforce_budget перед вызовом):
- lifetime (gigachat_token_budget) — суммарный расход за всё время из llm_usage;
- per-run (gigachat_run_token_budget) — расход в рамках одного прогона
  (демо, один цикл пайплайна), считается в памяти и сбрасывается
  reset_run_budget() на границе прогона.
При превышении любого из них вызов в GigaChat не идёт — enforce_budget
бросает BudgetExceededError, вызывающий код уходит в шаблонный fallback.
"""

import math
from typing import Any

import structlog
from sqlalchemy import text

from app.config import settings
from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()

# Эмпирика для русскоязычного текста в BPE-токенизаторах: ~3 символа на токен.
# Оценка сознательно консервативна (завышает расход — безопаснее для квоты).
# TODO: откалибровать по реальному tokens/count API после получения креденшелов.
CHARS_PER_TOKEN = 3.0


class BudgetExceededError(Exception):
    """Бюджет токенов исчерпан — вызов в GigaChat не выполняется."""


# Потрачено токенов в текущем прогоне (в памяти процесса).
# Сбрасывается reset_run_budget() на границе прогона (цикл пайплайна, демо).
_run_tokens_used = 0


def estimate_tokens(prompt_text: str) -> int:
    return math.ceil(len(prompt_text) / CHARS_PER_TOKEN)


def reset_run_budget() -> None:
    """Обнулить пер-ран счётчик — вызывать в начале логического прогона."""
    global _run_tokens_used
    _run_tokens_used = 0


def run_tokens_used() -> int:
    return _run_tokens_used


async def lifetime_tokens_used() -> int:
    """Суммарный расход токенов за всё время (из llm_usage)."""
    async with postgres_client.engine.connect() as conn:
        result = await conn.execute(
            text("SELECT COALESCE(sum(total_tokens), 0) FROM llm_usage")
        )
        return int(result.scalar_one())


async def enforce_budget(next_call_tokens: int, operation: str) -> None:
    """Проверить оба бюджета перед вызовом LLM. Бросает BudgetExceededError."""
    run_projected = _run_tokens_used + next_call_tokens
    if run_projected > settings.gigachat_run_token_budget:
        log.warning(
            "budget_exceeded_run",
            operation=operation,
            run_used=_run_tokens_used,
            next_call=next_call_tokens,
            limit=settings.gigachat_run_token_budget,
        )
        raise BudgetExceededError(
            f"Пер-ран бюджет исчерпан: {run_projected} > "
            f"{settings.gigachat_run_token_budget} токенов"
        )
    lifetime = await lifetime_tokens_used()
    if lifetime + next_call_tokens > settings.gigachat_token_budget:
        log.warning(
            "budget_exceeded_lifetime",
            operation=operation,
            lifetime_used=lifetime,
            next_call=next_call_tokens,
            limit=settings.gigachat_token_budget,
        )
        raise BudgetExceededError(
            f"Суммарный бюджет исчерпан: {lifetime + next_call_tokens} > "
            f"{settings.gigachat_token_budget} токенов"
        )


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
    global _run_tokens_used
    _run_tokens_used += total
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
