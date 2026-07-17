"""Применяет CONTRIBUTES_TO для синтетического графа целей (Часть B).

Связи посчитаны заранее в generate_synthetic_goals.py (автор данных знает
структуру наперёд — эмбеддинги+LLM здесь избыточны, см. docs там же) и
сохранены в data/generated/synthetic_contributes_to.json. Применяются
ПОСЛЕ import_goals.py, когда goal_id уже существуют в графе как узлы Goal.

Запуск из backend/: python -m scripts.apply_synthetic_links
"""

import asyncio
import json
from pathlib import Path

import structlog

from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

REPO_ROOT = Path(__file__).parents[2]
LINKS_FILE = REPO_ROOT / "data" / "generated" / "synthetic_contributes_to.json"


async def apply_links() -> int:
    links: list[list[int]] = json.loads(LINKS_FILE.read_text(encoding="utf-8"))
    async with neo4j_client.session() as session:
        for child_id, parent_id in links:
            await session.run(
                """
                MATCH (child:Goal {goal_id: $child_id}), (parent:Goal {goal_id: $parent_id})
                MERGE (child)-[:CONTRIBUTES_TO]->(parent)
                """,
                child_id=child_id,
                parent_id=parent_id,
            )
    log.info("synthetic_links_applied", count=len(links))
    return len(links)


async def main() -> None:
    if not LINKS_FILE.exists():
        raise SystemExit(
            f"Нет файла связей: {LINKS_FILE} — сначала запусти "
            "scripts.generate_synthetic_goals"
        )
    count = await apply_links()
    print(f"Применено связей CONTRIBUTES_TO: {count}")
    await neo4j_client.close()


if __name__ == "__main__":
    asyncio.run(main())
