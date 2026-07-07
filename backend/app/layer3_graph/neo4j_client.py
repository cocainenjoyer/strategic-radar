"""Обёртка над официальным neo4j driver.

Остальной код не работает с драйвером напрямую — только через
Neo4jClient.session(). Один клиент на процесс, закрывается в lifespan.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from neo4j import AsyncDriver, AsyncGraphDatabase, AsyncSession

from app.config import settings


class Neo4jClient:
    def __init__(self, uri: str, user: str, password: str) -> None:
        self._driver: AsyncDriver = AsyncGraphDatabase.driver(uri, auth=(user, password))

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self._driver.session() as session:
            yield session

    async def execute_read(self, query: str, **params: Any) -> list[dict[str, Any]]:
        """Читающий запрос, результат — списком словарей."""
        async with self.session() as session:
            result = await session.run(query, **params)
            return [record.data() async for record in result]

    async def execute_write(self, query: str, **params: Any) -> None:
        """Пишущий запрос в одной автокоммит-транзакции."""
        async with self.session() as session:
            await session.run(query, **params)

    async def verify_connectivity(self) -> None:
        await self._driver.verify_connectivity()

    async def close(self) -> None:
        await self._driver.close()


neo4j_client = Neo4jClient(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password)
