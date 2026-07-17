"""Импорт графа целей из Excel-выгрузки системы целеполагания.

Запуск из backend/: python -m scripts.import_goals [--file path/to/goals_export.xlsx]
Формат выгрузки и алгоритм — docs/DATA_SCHEMA.md. Идемпотентен (MERGE),
можно перезапускать на обновлённой выгрузке.

Связи CONTRIBUTES_TO между уровнями здесь НЕ создаются —
это scripts/link_goals_across_levels.py (T1.5).
"""

import argparse
import asyncio
from pathlib import Path
from typing import Any

import pandas as pd
import structlog

from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

REPO_ROOT = Path(__file__).parents[2]
DEFAULT_FILE = REPO_ROOT / "data" / "raw" / "goals_export.xlsx"

REQUIRED_COLUMNS = {
    "emp_code", "fio", "post", "department",
    "goal_id", "goal_name", "goal_type", "goal_weight",
    "key_result_id", "key_result_name", "result_plan", "result_fact", "prozt_fact",
}


def _opt(value: Any) -> Any:
    """NaN → None, чтобы не писать NaN в свойства узлов."""
    return None if pd.isna(value) else value


def load_frame(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path)
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"В выгрузке нет колонок: {sorted(missing)}")
    # Спека (DATA_SCHEMA.md) описывает уровень в колонке entity, но в реальной
    # выгрузке entity пустая, а уровень лежит в board — поддерживаем обе
    if "entity" not in df.columns:
        df["entity"] = pd.NA
    if "board" in df.columns:
        df["entity"] = df["entity"].fillna(df["board"])
    if df["entity"].isna().all():
        raise ValueError("Ни entity, ни board не заполнены — неоткуда взять уровень")
    return df


async def import_goals(df: pd.DataFrame) -> dict[str, int]:
    counts = {"levels": 0, "managers": 0, "goals": 0, "key_results": 0, "metrics": 0}
    async with neo4j_client.session() as session:
        # Шаг 1: уровни менеджмента
        for level_code in df["entity"].dropna().unique():
            await session.run(
                "MERGE (:ManagementLevel {code: $code})", code=str(level_code)
            )
            counts["levels"] += 1

        # Шаг 2: руководители
        for emp_code, group in df.groupby("emp_code"):
            row = group.iloc[0]
            await session.run(
                """
                MERGE (m:Manager {emp_code: $emp_code})
                SET m.full_name = $fio, m.position = $post, m.department = $department
                WITH m
                MERGE (l:ManagementLevel {code: $level})
                MERGE (m)-[:HAS_LEVEL]->(l)
                """,
                emp_code=str(emp_code),
                fio=_opt(row["fio"]),
                post=_opt(row["post"]),
                department=_opt(row["department"]),
                level=str(row["entity"]),
            )
            counts["managers"] += 1

        # Шаг 3: цели (дедупликация по goal_id — у цели несколько строк-КР)
        for _, group in df.groupby("goal_id"):
            row = group.iloc[0]
            await session.run(
                """
                MERGE (g:Goal {goal_id: $goal_id})
                SET g.name = $name, g.goal_type = $goal_type,
                    g.level = $level, g.weight = $weight
                WITH g
                MERGE (m:Manager {emp_code: $emp_code})
                MERGE (m)-[:OWNS_GOAL]->(g)
                """,
                goal_id=int(row["goal_id"]),
                name=_opt(row["goal_name"]),
                goal_type=_opt(row["goal_type"]),
                level=str(row["entity"]),
                weight=None if pd.isna(row["goal_weight"]) else int(row["goal_weight"]),
                emp_code=str(row["emp_code"]),
            )
            counts["goals"] += 1

        # Шаг 4: ключевые результаты и метрики
        for _, row in df.iterrows():
            if pd.isna(row["key_result_id"]):
                continue
            kr_id = int(row["key_result_id"])
            await session.run(
                """
                MERGE (kr:KeyResult {key_result_id: $kr_id})
                SET kr.name = $name
                WITH kr
                MERGE (g:Goal {goal_id: $goal_id})
                MERGE (g)-[:HAS_KEY_RESULT]->(kr)
                """,
                kr_id=kr_id,
                name=_opt(row["key_result_name"]),
                goal_id=int(row["goal_id"]),
            )
            counts["key_results"] += 1

            if pd.notna(row["result_plan"]) or pd.notna(row["result_fact"]):
                await session.run(
                    """
                    MERGE (met:Metric {metric_id: $metric_id})
                    SET met.name = $name, met.plan = $plan, met.fact = $fact,
                        met.plan_fact_ratio = $ratio,
                        met.polarity = coalesce($polarity, met.polarity)
                    WITH met
                    MERGE (kr:KeyResult {key_result_id: $kr_id})
                    MERGE (kr)-[:MEASURED_BY]->(met)
                    """,
                    metric_id=f"metric_{kr_id}",
                    name=_opt(row["key_result_name"]),
                    plan=_opt(row["result_plan"]),
                    fact=_opt(row["result_fact"]),
                    ratio=_opt(row["prozt_fact"]),
                    # Опциональная колонка (A-часть детектора конфликтов, T1.6):
                    # в реальной выгрузке Сбера её нет — coalesce не затирает
                    # ранее проставленную полярность значением None.
                    polarity=(
                        _opt(row["metric_polarity"]) if "metric_polarity" in row else None
                    ),
                    kr_id=kr_id,
                )
                counts["metrics"] += 1
    return counts


async def main() -> None:
    parser = argparse.ArgumentParser(description="Импорт графа целей из Excel")
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    args = parser.parse_args()

    if not args.file.exists():
        raise SystemExit(f"Файл не найден: {args.file}")

    df = load_frame(args.file)
    log.info("goals_export_loaded", file=str(args.file), rows=len(df))
    counts = await import_goals(df)
    await neo4j_client.close()
    log.info("goals_imported", **counts)


if __name__ == "__main__":
    asyncio.run(main())
