"""Запуск discovery новых тем (T3.15).

Кластеризует неклассифицированные сигналы и выгружает кандидатов в темы
на ручное подтверждение. Раз в неделю (cron) или вручную.

Запуск из backend/: python -m scripts.run_topic_discovery [--lookback-days 90]
Выход:
- data/generated/theme_candidates.csv — на подтверждение (колонка confirmed)
- data/generated/theme_candidates_signals.json — привязка cluster_id → signal_ids
  (нужна promote_themes.py, чтобы связать сигналы кластера с новой темой)
"""

import argparse
import asyncio
import csv
import json
from pathlib import Path

import structlog

from app.layer2_extract.gigachat_client import GigaChatClient
from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client
from app.layer4_analytics.topic_discovery import LOOKBACK_DAYS, run_discovery

log = structlog.get_logger()

GENERATED_DIR = Path(__file__).parents[2] / "data" / "generated"
CSV_FILE = GENERATED_DIR / "theme_candidates.csv"
MAPPING_FILE = GENERATED_DIR / "theme_candidates_signals.json"


async def main() -> None:
    parser = argparse.ArgumentParser(description="Discovery новых тем")
    parser.add_argument("--lookback-days", type=int, default=LOOKBACK_DAYS)
    args = parser.parse_args()

    result = await run_discovery(GigaChatClient(), lookback_days=args.lookback_days)
    await neo4j_client.close()
    await postgres_client.close()

    if result.reason:
        print(f"Discovery не запускалась: {result.reason}")
        return
    if not result.candidates:
        print(f"Кластеров-кандидатов не найдено (unclassified: {result.total_unclassified}).")
        return

    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    with CSV_FILE.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["cluster_id", "slug", "name", "description", "sample_size",
             "sample_titles", "confirmed"]
        )
        for c in result.candidates:
            writer.writerow(
                [c.cluster_id, c.slug, c.name, c.description, c.sample_size,
                 " | ".join(c.sample_titles), ""]
            )
    mapping = {str(c.cluster_id): c.signal_ids for c in result.candidates}
    MAPPING_FILE.write_text(json.dumps(mapping, ensure_ascii=False, indent=2))

    print(f"Кандидатов в темы: {len(result.candidates)} → {CSV_FILE}")
    print("Проставь confirmed=1 в подтверждённых строках, затем: "
          "python -m scripts.promote_themes")


if __name__ == "__main__":
    asyncio.run(main())
