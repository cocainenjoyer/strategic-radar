"""Эмбеддинги текстов — единая точка получения векторов.

Провайдер MVP — GigaChat Embeddings API. Протокол Embedder позволяет
подменить провайдера (локальная модель, фейк в тестах) без изменения
потребителей: link_goals_across_levels (T1.5) и детектор дублей (T1.6).
"""

import asyncio
import time
from typing import Protocol

import numpy as np
import structlog
from gigachat import GigaChat

from app.config import settings
from app.layer2_extract.usage import enforce_budget, estimate_tokens, record_usage

log = structlog.get_logger()

BATCH_SIZE = 64
MAX_RETRIES = 3


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class GigaChatEmbedder:
    def __init__(self) -> None:
        if not settings.gigachat_credentials:
            raise RuntimeError("GIGACHAT_CREDENTIALS не задан — эмбеддинги недоступны")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        async with GigaChat(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            verify_ssl_certs=settings.gigachat_verify_ssl,
        ) as client:
            for start in range(0, len(texts), BATCH_SIZE):
                batch = texts[start : start + BATCH_SIZE]
                # Проверка бюджета до вызова API — при превышении
                # BudgetExceededError, вызывающий код обрабатывает сам.
                await enforce_budget(
                    sum(estimate_tokens(t) for t in batch), "embeddings"
                )
                for attempt in range(1, MAX_RETRIES + 1):
                    started = time.monotonic()
                    try:
                        response = await client.aembeddings(
                            texts=batch, model=settings.gigachat_embeddings_model
                        )
                        vectors.extend([item.embedding for item in response.data])
                        api_tokens = [
                            item.usage.prompt_tokens
                            for item in response.data
                            if item.usage is not None
                        ]
                        await record_usage(
                            operation="embeddings",
                            model=settings.gigachat_embeddings_model,
                            prompt_tokens=(
                                sum(api_tokens)
                                if api_tokens
                                else sum(estimate_tokens(t) for t in batch)
                            ),
                            latency_sec=round(time.monotonic() - started, 2),
                            is_estimate=not api_tokens,
                            correlation_id=f"batch:{len(batch)} texts",
                        )
                        break
                    except Exception as exc:
                        if attempt == MAX_RETRIES:
                            await record_usage(
                                operation="embeddings",
                                model=settings.gigachat_embeddings_model,
                                prompt_tokens=sum(estimate_tokens(t) for t in batch),
                                is_estimate=True,
                                error=f"{type(exc).__name__}: {exc}"[:500],
                            )
                            raise
                        delay = 2**attempt
                        log.warning("embeddings_retry", attempt=attempt, delay=delay)
                        await asyncio.sleep(delay)
        return vectors


class LocalEmbedder:
    """Локальная модель sentence-transformers — вариант без GigaChat
    (docs/ROADMAP.md T1.5). Требует extra: pip install -e '.[local-embeddings]'.
    """

    def __init__(self, model_name: str = "paraphrase-multilingual-MiniLM-L12-v2") -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "sentence-transformers не установлен — "
                "uv pip install -e '.[local-embeddings]'"
            ) from exc
        self._model = SentenceTransformer(model_name)
        log.info("local_embedder_loaded", model=model_name)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = await asyncio.to_thread(self._model.encode, texts)
        return [list(map(float, v)) for v in vectors]


def default_embedder() -> Embedder:
    """GigaChat при наличии креденшелов, иначе локальная модель."""
    if settings.gigachat_credentials:
        return GigaChatEmbedder()
    log.warning("no_gigachat_credentials_using_local_embedder")
    return LocalEmbedder()


def cosine_similarity_matrix(a: list[list[float]], b: list[list[float]]) -> np.ndarray:
    """Матрица косинусных близостей len(a) x len(b)."""
    mat_a = np.asarray(a, dtype=np.float64)
    mat_b = np.asarray(b, dtype=np.float64)
    norm_a = np.linalg.norm(mat_a, axis=1, keepdims=True)
    norm_b = np.linalg.norm(mat_b, axis=1, keepdims=True)
    return (mat_a / norm_a) @ (mat_b / norm_b).T
