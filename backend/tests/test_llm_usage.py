"""Тесты мониторинга токенов: оценка, запись и агрегат в llm_usage."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

from app.layer2_extract import usage
from app.layer2_extract.usage import (
    BudgetExceededError,
    enforce_budget,
    estimate_tokens,
    record_usage,
    reset_run_budget,
    run_tokens_used,
    usage_summary,
)
from app.layer3_graph.postgres_client import postgres_client


def test_estimate_tokens_russian_text() -> None:
    # ~3 символа на токен, округление вверх
    assert estimate_tokens("абв") == 1
    assert estimate_tokens("абвг") == 2
    assert estimate_tokens("") == 0
    text_1500 = "а" * 1500
    assert estimate_tokens(text_1500) == 500


async def test_run_budget_blocks_over_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    # Пер-ран бюджет проверяется до обращения к БД — тест без инфраструктуры.
    monkeypatch.setattr(usage.settings, "gigachat_run_token_budget", 1000)
    reset_run_budget()
    usage._run_tokens_used = 900  # уже потрачено в прогоне
    with pytest.raises(BudgetExceededError, match="Пер-ран"):
        await enforce_budget(next_call_tokens=200, operation="extract")
    reset_run_budget()


async def test_run_budget_allows_within_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usage.settings, "gigachat_run_token_budget", 1000)
    # lifetime-ветку подменяем, чтобы не ходить в БД
    async def _fake_lifetime() -> int:
        return 0

    monkeypatch.setattr(usage, "lifetime_tokens_used", _fake_lifetime)
    monkeypatch.setattr(usage.settings, "gigachat_token_budget", 5_000_000)
    reset_run_budget()
    await enforce_budget(next_call_tokens=500, operation="extract")  # не бросает


def test_reset_run_budget() -> None:
    usage._run_tokens_used = 12345
    reset_run_budget()
    assert run_tokens_used() == 0


@pytest.fixture
async def usage_cleanup() -> AsyncIterator[None]:
    try:
        await postgres_client.verify_connectivity()
    except Exception:
        pytest.skip("PostgreSQL недоступен — подними docker-compose up -d postgres")
    yield
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM llm_usage WHERE correlation_id LIKE 'test-usage%'")
        )


async def test_record_and_summary(usage_cleanup: None) -> None:
    await record_usage(
        operation="extract",
        model="GigaChat-Pro",
        prompt_tokens=1000,
        completion_tokens=200,
        latency_sec=2.5,
        is_estimate=False,
        correlation_id="test-usage-1",
    )
    await record_usage(
        operation="extract",
        model="GigaChat-Pro",
        prompt_tokens=500,
        completion_tokens=100,
        is_estimate=True,
        correlation_id="test-usage-2",
    )
    await record_usage(
        operation="embeddings",
        model="Embeddings",
        prompt_tokens=50,
        is_estimate=True,
        correlation_id="test-usage-3",
        error="TimeoutError: пример ошибки",
    )

    summary = {row["operation"]: row for row in await usage_summary(days=1)}

    extract = summary["extract"]
    assert extract["calls"] >= 2
    assert extract["total_tokens"] >= 1800  # 1200 + 600
    assert extract["has_estimates"] is True

    embeddings = summary["embeddings"]
    assert embeddings["errors"] >= 1
