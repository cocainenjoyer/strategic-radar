"""Инициализация схемы Neo4j и PostgreSQL.

Запуск из backend/: python -m scripts.init_schema
Идемпотентен — можно перезапускать (IF NOT EXISTS везде).
"""

import asyncio
from pathlib import Path

import structlog
from sqlalchemy import text

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()

SCRIPTS_DIR = Path(__file__).parent


def _split_statements(script: str) -> list[str]:
    """Убирает //-комментарии и режет скрипт на statements по ';'."""
    lines = [line for line in script.splitlines() if not line.strip().startswith(("//", "--"))]
    return [stmt.strip() for stmt in "\n".join(lines).split(";") if stmt.strip()]


async def init_neo4j() -> None:
    script = (SCRIPTS_DIR / "cypher" / "init_schema.cypher").read_text()
    statements = _split_statements(script)
    for stmt in statements:
        await neo4j_client.execute_write(stmt)
    log.info("neo4j_schema_initialized", statements=len(statements))


async def init_postgres() -> None:
    sql_files = sorted((SCRIPTS_DIR / "sql").glob("*.sql"))
    async with postgres_client.engine.begin() as conn:
        for sql_file in sql_files:
            # asyncpg не умеет несколько statements в одном запросе — режем по ';'
            for stmt in _split_statements(sql_file.read_text()):
                await conn.execute(text(stmt))
            log.info("postgres_migration_applied", file=sql_file.name)


async def main() -> None:
    await init_neo4j()
    await init_postgres()
    await neo4j_client.close()
    await postgres_client.close()
    log.info("schema_ready")


if __name__ == "__main__":
    asyncio.run(main())
