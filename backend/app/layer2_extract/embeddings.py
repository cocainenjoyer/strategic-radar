"""Эмбеддинги текстов — единая точка получения векторов.

Провайдер MVP — GigaChat Embeddings API. Протокол Embedder позволяет
подменить провайдера (локальная модель, фейк в тестах) без изменения
потребителей: link_goals_across_levels (T1.5) и детектор дублей (T1.6).
"""

import asyncio
from typing import Protocol

import numpy as np
import structlog
from gigachat import GigaChat

from app.config import settings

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
                for attempt in range(1, MAX_RETRIES + 1):
                    try:
                        response = await client.aembeddings(
                            texts=batch, model=settings.gigachat_embeddings_model
                        )
                        vectors.extend([item.embedding for item in response.data])
                        break
                    except Exception:
                        if attempt == MAX_RETRIES:
                            raise
                        delay = 2**attempt
                        log.warning("embeddings_retry", attempt=attempt, delay=delay)
                        await asyncio.sleep(delay)
        return vectors


def cosine_similarity_matrix(a: list[list[float]], b: list[list[float]]) -> np.ndarray:
    """Матрица косинусных близостей len(a) x len(b)."""
    mat_a = np.asarray(a, dtype=np.float64)
    mat_b = np.asarray(b, dtype=np.float64)
    norm_a = np.linalg.norm(mat_a, axis=1, keepdims=True)
    norm_b = np.linalg.norm(mat_b, axis=1, keepdims=True)
    return (mat_a / norm_a) @ (mat_b / norm_b).T
