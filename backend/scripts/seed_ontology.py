"""Seed онтологии в Neo4j (T2.1).

Запуск из backend/: python -m scripts.seed_ontology
Читает data/seed/{themes,own_products}.yaml и создаёт:
- узлы MarketTheme;
- узел OwnCompany, свои Product{owner='OwnCompany'} и Segment + TARGETS;
- SUBSTITUTES между своими продуктами (пары каннибализации);
- CONTRIBUTES_TO от своих продуктов к целям (если goal_id есть в графе).

Идемпотентен (MERGE).
"""

import asyncio
from pathlib import Path
from typing import Any

import structlog
import yaml

from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

SEED_DIR = Path(__file__).parents[2] / "data" / "seed"
OWN_COMPANY = "OwnCompany"


def _load(name: str) -> dict[str, Any]:
    with (SEED_DIR / name).open() as f:
        data: dict[str, Any] = yaml.safe_load(f)
        return data


async def seed_themes() -> int:
    themes = _load("themes.yaml")["themes"]
    async with neo4j_client.session() as session:
        for theme in themes:
            await session.run(
                """
                MERGE (t:MarketTheme {slug: $slug})
                SET t.name = $name, t.description = $description
                """,
                slug=theme["slug"],
                name=theme["name"],
                description=theme["description"],
            )
            # RELATES_TO к целям уровня B — для StrategicRelevance (T3.6).
            # related_goals (ярлыки) — только документация; рёбра создаются
            # из related_goal_ids с реальными goal_id.
            for goal_id in theme.get("related_goal_ids", []):
                result = await session.run(
                    """
                    MATCH (t:MarketTheme {slug: $slug}), (g:Goal {goal_id: $goal_id})
                    MERGE (t)-[:RELATES_TO]->(g)
                    RETURN count(g) AS linked
                    """,
                    slug=theme["slug"],
                    goal_id=goal_id,
                )
                record = await result.single()
                if not (record and record["linked"]):
                    log.warning(
                        "theme_goal_not_found", theme=theme["slug"], goal_id=goal_id
                    )
    return len(themes)


async def seed_own_products() -> dict[str, int]:
    config = _load("own_products.yaml")
    counts = {"segments": 0, "products": 0, "substitutes": 0, "goal_links": 0}

    async with neo4j_client.session() as session:
        await session.run(
            "MERGE (c:OwnCompany {name: $name})", name=OWN_COMPANY
        )
        for segment in config.get("segments", []):
            await session.run(
                """
                MERGE (s:Segment {name: $name})
                SET s.description = $description
                """,
                name=segment["name"],
                description=segment.get("description"),
            )
            counts["segments"] += 1

        for product in config["own_products"]:
            await session.run(
                """
                MERGE (p:Product {canonical_name: $name, owner: $owner})
                SET p.category = $category, p.metric = $metric,
                    p.polarity = $polarity, p.rate = $rate, p.margin = $margin
                """,
                name=product["canonical_name"],
                owner=OWN_COMPANY,
                category=product["category"],
                metric=product["metric"],
                polarity=product["polarity"],
                rate=product.get("current_rate"),
                margin=product.get("margin"),
            )
            counts["products"] += 1

            for segment_name in product.get("targets", []):
                await session.run(
                    """
                    MATCH (p:Product {canonical_name: $name, owner: $owner}),
                          (s:Segment {name: $segment})
                    MERGE (p)-[:TARGETS]->(s)
                    """,
                    name=product["canonical_name"],
                    owner=OWN_COMPANY,
                    segment=segment_name,
                )

            for goal_link in product.get("contributes_to_goals", []):
                result = await session.run(
                    """
                    MATCH (p:Product {canonical_name: $name, owner: $owner}),
                          (g:Goal {goal_id: $goal_id})
                    MERGE (p)-[r:CONTRIBUTES_TO]->(g)
                    SET r.weight = $weight
                    RETURN count(r) AS linked
                    """,
                    name=product["canonical_name"],
                    owner=OWN_COMPANY,
                    goal_id=goal_link["goal_id"],
                    weight=goal_link.get("weight"),
                )
                record = await result.single()
                if record and record["linked"]:
                    counts["goal_links"] += 1
                else:
                    log.warning(
                        "goal_not_found_for_product",
                        product=product["canonical_name"],
                        goal_id=goal_link["goal_id"],
                    )

        # SUBSTITUTES вторым проходом — обе стороны пары уже созданы
        for product in config["own_products"]:
            for substitute in product.get("substitutes", []):
                await session.run(
                    """
                    MATCH (a:Product {canonical_name: $a, owner: $owner}),
                          (b:Product {canonical_name: $b, owner: $owner})
                    MERGE (a)-[:SUBSTITUTES]->(b)
                    """,
                    a=product["canonical_name"],
                    b=substitute,
                    owner=OWN_COMPANY,
                )
                counts["substitutes"] += 1
    return counts


async def main() -> None:
    themes = await seed_themes()
    counts = await seed_own_products()
    await neo4j_client.close()
    log.info("ontology_seeded", themes=themes, **counts)


if __name__ == "__main__":
    asyncio.run(main())
