"""Промоушен подтверждённых тем-кандидатов (T3.16).

Читает data/generated/theme_candidates.csv (после ручного подтверждения:
confirmed ∈ {1,true,yes,да}), добавляет темы в data/seed/themes.yaml,
создаёт узлы MarketTheme и привязывает сигналы своего кластера через
BELONGS_TO_THEME (theme_status → 'classified').

Запуск из backend/: python -m scripts.promote_themes [--dry-run]
"""

import argparse
import asyncio
import csv
import json
from pathlib import Path
from typing import Any

import structlog
import yaml

from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

GENERATED_DIR = Path(__file__).parents[2] / "data" / "generated"
CSV_FILE = GENERATED_DIR / "theme_candidates.csv"
MAPPING_FILE = GENERATED_DIR / "theme_candidates_signals.json"
THEMES_FILE = Path(__file__).parents[2] / "data" / "seed" / "themes.yaml"

_TRUTHY = {"1", "true", "yes", "да", "y"}

_LINK_SIGNALS = """
UNWIND $signal_ids AS sid
MATCH (sig:Signal {signal_id: sid})
MATCH (t:MarketTheme {slug: $slug})
MERGE (sig)-[r:BELONGS_TO_THEME]->(t)
SET sig.theme_status = 'classified', r.confidence = 1.0
"""


def _confirmed_rows() -> list[dict[str, str]]:
    with CSV_FILE.open(encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r["confirmed"].strip().lower() in _TRUTHY]


def _append_to_themes_yaml(rows: list[dict[str, str]]) -> None:
    doc: dict[str, Any] = yaml.safe_load(THEMES_FILE.read_text())
    existing = {t["slug"] for t in doc["themes"]}
    for row in rows:
        if row["slug"] in existing:
            continue
        doc["themes"].append(
            {
                "slug": row["slug"],
                "name": row["name"],
                "description": row["description"],
                "discovered": True,  # помечаем происхождение (discovery)
            }
        )
    THEMES_FILE.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


async def main() -> None:
    parser = argparse.ArgumentParser(description="Промоушен тем-кандидатов")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    rows = _confirmed_rows()
    if not rows:
        print("Подтверждённых кандидатов нет (проставь confirmed в CSV).")
        return
    mapping = json.loads(MAPPING_FILE.read_text()) if MAPPING_FILE.exists() else {}

    print(f"Подтверждено тем: {len(rows)}")
    for row in rows:
        print(f"  - {row['slug']} ({row['name']}), сигналов: "
              f"{len(mapping.get(row['cluster_id'], []))}")
    if args.dry_run:
        print("dry-run: изменения не применяются.")
        return

    _append_to_themes_yaml(rows)
    for row in rows:
        await neo4j_client.execute_write(
            "MERGE (t:MarketTheme {slug: $slug}) SET t.name = $name, "
            "t.description = $description",
            slug=row["slug"], name=row["name"], description=row["description"],
        )
        signal_ids = mapping.get(row["cluster_id"], [])
        if signal_ids:
            await neo4j_client.execute_write(
                _LINK_SIGNALS, slug=row["slug"], signal_ids=signal_ids
            )
    await neo4j_client.close()
    print(f"Темы добавлены в {THEMES_FILE.name} и граф.")


if __name__ == "__main__":
    asyncio.run(main())
