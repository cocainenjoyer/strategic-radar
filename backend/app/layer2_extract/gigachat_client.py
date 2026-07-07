"""Обёртка над официальным GigaChat SDK (T2.4).

Единственная точка чат-вызовов LLM. Retry с exponential backoff,
логирование запросов и ответов без утечки credentials.
"""

import asyncio
import time
from typing import Protocol

import structlog
from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole

from app.config import settings

log = structlog.get_logger()

MAX_RETRIES = 3


class LLMClient(Protocol):
    """Контракт для подмены в тестах: промпт → текст ответа."""

    async def chat(self, prompt: str, temperature: float = 0.1) -> str: ...


class GigaChatClient:
    def __init__(self) -> None:
        if not settings.gigachat_credentials:
            raise RuntimeError("GIGACHAT_CREDENTIALS не задан — LLM недоступна")

    async def chat(self, prompt: str, temperature: float = 0.1) -> str:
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
                    log.info(
                        "gigachat_response",
                        model=settings.gigachat_model,
                        prompt_chars=len(prompt),
                        response_chars=len(content),
                        latency_sec=round(time.monotonic() - started, 2),
                    )
                    return content
                except Exception as exc:
                    if attempt == MAX_RETRIES:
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
