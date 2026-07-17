"""Очистка тестовых данных перед демо (не production-миграция, разовый скрипт).

Убирает карточки/досье/фидбек, накопленные в ходе разработки, чтобы на
демонстрации не было мусора вперемешку со свежими результатами.

Чистит: recommendations, strategic_briefings, feedback.
НЕ трогает: llm_usage (история расхода токенов копится, не сбрасывается),
raw_documents (документы переиспользуются для карточек без повторного
парсинга), граф в Neo4j (Signal/Competitor/Product/Goal/Manager и т.д.).

Требует явного --yes, чтобы не грохнуть данные случайным запуском.

Запуск из backend/: python -m scripts.reset_demo_state --yes
"""

import argparse
import asyncio

import structlog
from sqlalchemy import text

from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()

TABLES_TO_CLEAR = ["recommendations", "strategic_briefings", "feedback"]


async def reset() -> dict[str, int]:
    counts: dict[str, int] = {}
    async with postgres_client.engine.begin() as conn:
        for table in TABLES_TO_CLEAR:
            result = await conn.execute(text(f"DELETE FROM {table}"))
            counts[table] = result.rowcount
    return counts


async def main() -> None:
    parser = argparse.ArgumentParser(description="Очистка тестовых данных перед демо")
    parser.add_argument(
        "--yes", action="store_true",
        help="подтверждение — без флага скрипт ничего не удалит",
    )
    args = parser.parse_args()

    if not args.yes:
        print(f"Будут очищены таблицы: {', '.join(TABLES_TO_CLEAR)}")
        print("Ничего не удалено — запусти с флагом --yes для подтверждения.")
        return

    counts = await reset()
    print("Удалено строк:")
    for table, n in counts.items():
        print(f"  {table}: {n}")
    log.info("demo_state_reset", **counts)
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
