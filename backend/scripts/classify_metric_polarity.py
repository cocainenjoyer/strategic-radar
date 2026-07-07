"""LLM-классификация полярности метрик с ручной проверкой (решение техлида).

Двухстадийный процесс, аналогичный link_goals_across_levels:

  1. python -m scripts.classify_metric_polarity --stage=propose
     Каждая метрика графа без полярности прогоняется через GigaChat
     (промпт data/seed/prompts/metric_polarity.md). Результат — CSV
     data/generated/metric_polarity.csv с колонкой confidence.

  2. Человек проверяет строки с confidence < 0.8 (порог ревью),
     правит polarity и ставит confirmed=true. Строки с высокой
     уверенностью можно подтверждать пачкой.

  3. python -m scripts.classify_metric_polarity --stage=apply
     Подтверждённые строки записывают polarity на узлы Metric —
     после этого начинает работать детектор конфликтов целей.

Требует GIGACHAT_CREDENTIALS (стадия propose).
"""

import argparse
import asyncio
import csv
import json
import re
from pathlib import Path

import structlog

from app.layer2_extract.gigachat_client import GigaChatClient, LLMClient
from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

REPO_ROOT = Path(__file__).parents[2]
DEFAULT_CSV = REPO_ROOT / "data" / "generated" / "metric_polarity.csv"
PROMPT_FILE = REPO_ROOT / "data" / "seed" / "prompts" / "metric_polarity.md"

REVIEW_THRESHOLD = 0.8
CSV_COLUMNS = ["metric_id", "metric_name", "goal_name", "polarity", "confidence",
               "reason", "confirmed"]

VALID_POLARITIES = {"higher_is_better", "lower_is_better"}


def _strip_json(text: str) -> str:
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    return match.group(1) if match else text.strip()


async def classify_one(llm: LLMClient, metric_name: str, goal_name: str) -> dict[str, object]:
    prompt = (
        PROMPT_FILE.read_text()
        .replace("{{METRIC_NAME}}", metric_name)
        .replace("{{GOAL_NAME}}", goal_name or "—")
    )
    response = await llm.chat(
        prompt, temperature=0.1, operation="metric_polarity", correlation_id=metric_name
    )
    data = json.loads(_strip_json(response))
    if data.get("polarity") not in VALID_POLARITIES:
        raise ValueError(f"невалидная полярность: {data.get('polarity')}")
    return {
        "polarity": data["polarity"],
        "confidence": float(data.get("confidence", 0.0)),
        "reason": str(data.get("reason", ""))[:300],
    }


async def stage_propose(csv_path: Path) -> None:
    rows = await neo4j_client.execute_read(
        """
        MATCH (met:Metric) WHERE met.polarity IS NULL
        OPTIONAL MATCH (g:Goal)-[:HAS_KEY_RESULT|MEASURED_BY*1..2]->(met)
        RETURN met.metric_id AS metric_id, met.name AS name,
               head(collect(g.name)) AS goal_name
        ORDER BY met.metric_id
        """
    )
    if not rows:
        log.info("no_metrics_without_polarity")
        return

    llm = GigaChatClient()
    results = []
    for row in rows:
        try:
            verdict = await classify_one(llm, row["name"] or "", row["goal_name"] or "")
        except Exception as exc:  # noqa: BLE001 — одна метрика не роняет прогон
            log.warning("polarity_classify_failed", metric_id=row["metric_id"], error=str(exc))
            verdict = {"polarity": "", "confidence": 0.0, "reason": f"ошибка: {exc}"[:300]}
        results.append(
            {
                "metric_id": row["metric_id"],
                "metric_name": row["name"],
                "goal_name": row["goal_name"] or "",
                "confirmed": "",
                **verdict,
            }
        )

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(sorted(results, key=lambda r: float(r["confidence"])))
    needs_review = sum(1 for r in results if float(r["confidence"]) < REVIEW_THRESHOLD)
    log.info(
        "polarity_candidates_written",
        file=str(csv_path),
        metrics=len(results),
        needs_review_below_08=needs_review,
    )


async def stage_apply(csv_path: Path) -> None:
    if not csv_path.exists():
        raise SystemExit(f"Нет файла: {csv_path} — сначала --stage=propose")
    with csv_path.open() as f:
        rows = list(csv.DictReader(f))

    confirmed = [
        r
        for r in rows
        if r["confirmed"].strip().lower() in {"true", "1", "yes", "да"}
        and r["polarity"] in VALID_POLARITIES
    ]
    async with neo4j_client.session() as session:
        for row in confirmed:
            await session.run(
                """
                MATCH (met:Metric {metric_id: $metric_id})
                SET met.polarity = $polarity,
                    met.polarity_confidence = $confidence,
                    met.polarity_source = 'llm_confirmed'
                """,
                metric_id=row["metric_id"],
                polarity=row["polarity"],
                confidence=float(row["confidence"] or 0),
            )
    log.info("polarity_applied", total_rows=len(rows), confirmed=len(confirmed))


async def main() -> None:
    parser = argparse.ArgumentParser(description="Классификация полярности метрик")
    parser.add_argument("--stage", choices=["propose", "apply"], required=True)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    args = parser.parse_args()

    if args.stage == "propose":
        await stage_propose(args.csv)
    else:
        await stage_apply(args.csv)
    await neo4j_client.close()


if __name__ == "__main__":
    asyncio.run(main())
