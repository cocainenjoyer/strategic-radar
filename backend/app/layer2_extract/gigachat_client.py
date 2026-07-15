"""Обёртка над официальным GigaChat SDK (T2.4).

Единственная точка чат-вызовов LLM. Retry с exponential backoff,
логирование запросов и ответов без утечки credentials. Каждый вызов
записывает потребление токенов в llm_usage (из usage ответа API).
"""

import asyncio
import time
from typing import Protocol

import structlog
from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole

from app.config import settings
from app.layer2_extract.usage import enforce_budget, estimate_tokens, record_usage

log = structlog.get_logger()

MAX_RETRIES = 3


class LLMClient(Protocol):
    """Контракт для подмены в тестах: промпт → текст ответа."""

    async def chat(
        self,
        prompt: str,
        temperature: float = 0.1,
        operation: str = "chat",
        correlation_id: str | None = None,
    ) -> str: ...


class GigaChatClient:
    def __init__(self) -> None:
        if not settings.gigachat_credentials:
            raise RuntimeError("GIGACHAT_CREDENTIALS не задан — LLM недоступна")

    async def chat(
        self,
        prompt: str,
        temperature: float = 0.1,
        operation: str = "chat",
        correlation_id: str | None = None,
    ) -> str:
        # Проверка бюджета до вызова: при превышении — BudgetExceededError,
        # вызывающий код уходит в шаблонный fallback (usage.enforce_budget).
        await enforce_budget(estimate_tokens(prompt), operation)
        payload = Chat(
            messages=[Messages(role=MessagesRole.USER, content=prompt)],
            model=settings.gigachat_model,
            temperature=temperature,
        )
        async with GigaChat(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            verify_ssl_certs=settings.gigachat_verify_ssl,
        ) as client:
            for attempt in range(1, MAX_RETRIES + 1):
                started = time.monotonic()
                try:
                    response = await client.achat(payload)
                    content = response.choices[0].message.content or ""
                    latency = round(time.monotonic() - started, 2)
                    usage = response.usage
                    await record_usage(
                        operation=operation,
                        model=settings.gigachat_model,
                        prompt_tokens=usage.prompt_tokens if usage else estimate_tokens(prompt),
                        completion_tokens=(
                            usage.completion_tokens if usage else estimate_tokens(content)
                        ),
                        latency_sec=latency,
                        is_estimate=usage is None,
                        correlation_id=correlation_id,
                    )
                    log.info(
                        "gigachat_response",
                        operation=operation,
                        model=settings.gigachat_model,
                        prompt_chars=len(prompt),
                        response_chars=len(content),
                        latency_sec=latency,
                    )
                    return content
                except Exception as exc:
                    if attempt == MAX_RETRIES:
                        await record_usage(
                            operation=operation,
                            model=settings.gigachat_model,
                            prompt_tokens=estimate_tokens(prompt),
                            is_estimate=True,
                            correlation_id=correlation_id,
                            error=f"{type(exc).__name__}: {exc}"[:500],
                        )
                        raise
                    delay = 2**attempt
                    log.warning(
                        "gigachat_retry",
                        attempt=attempt,
                        delay=delay,
                        error=type(exc).__name__,
                    )
                    await asyncio.sleep(delay)
        raise RuntimeError("unreachable")  # для mypy
