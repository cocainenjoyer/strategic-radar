"""Восстановление связей CONTRIBUTES_TO между уровнями целей (B-1 → B).

Двухстадийный процесс с ручным подтверждением (T1.5):

  1. python -m scripts.link_goals_across_levels --stage=propose
     Эмбеддинги названий целей, косинусная близость B-1 x B, кандидаты
     с близостью >= порога пишутся в data/generated/goal_links_candidates.csv.

  2. Человек проставляет confirmed=true/false в CSV.

  3. python -m scripts.link_goals_across_levels --stage=apply
     Подтверждённые пары становятся рёбрами (B-1)-[:CONTRIBUTES_TO]->(B).
"""

import argparse
import asyncio
import csv
from dataclasses import dataclass
from pathlib import Path

import structlog

from app.layer2_extract.embeddings import (
    Embedder,
    cosine_similarity_matrix,
    default_embedder,
)
from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

REPO_ROOT = Path(__file__).parents[2]
DEFAULT_CSV = REPO_ROOT / "data" / "generated" / "goal_links_candidates.csv"
# 0.75 по спеке — для GigaChat-эмбеддингов; локальная MiniLM даёт более
# низкие абсолютные близости, для неё рабочий порог ~0.5 (--threshold)
DEFAULT_THRESHOLD = 0.75

CSV_COLUMNS = ["goal_b1", "goal_b1_name", "goal_b", "goal_b_name", "similarity", "confirmed"]


@dataclass
class Candidate:
    goal_b1: int
    goal_b1_name: str
    goal_b: int
    goal_b_name: str
    similarity: float


def select_candidates(
    b1_goals: list[tuple[int, str]],
    b_goals: list[tuple[int, str]],
    b1_vectors: list[list[float]],
    b_vectors: list[list[float]],
    threshold: float,
) -> list[Candidate]:
    """Чистая логика отбора пар — тестируется без API эмбеддингов."""
    if not b1_goals or not b_goals:
        return []
    sim = cosine_similarity_matrix(b1_vectors, b_vectors)
    candidates = [
        Candidate(
            goal_b1=b1_goals[i][0],
            goal_b1_name=b1_goals[i][1],
            goal_b=b_goals[j][0],
            goal_b_name=b_goals[j][1],
            similarity=round(float(sim[i, j]), 4),
        )
        for i in range(len(b1_goals))
        for j in range(len(b_goals))
        if sim[i, j] >= threshold
    ]
    return sorted(candidates, key=lambda c: -c.similarity)


async def fetch_goals(level: str) -> list[tuple[int, str]]:
    rows = await neo4j_client.execute_read(
        "MATCH (g:Goal {level: $level}) WHERE g.name IS NOT NULL "
        "RETURN g.goal_id AS goal_id, g.name AS name ORDER BY g.goal_id",
        level=level,
    )
    return [(row["goal_id"], row["name"]) for row in rows]


async def stage_propose(csv_path: Path, threshold: float, embedder: Embedder) -> None:
    b1_goals = await fetch_goals("B-1")
    b_goals = await fetch_goals("B")
    if not b1_goals or not b_goals:
        raise SystemExit(f"Недостаточно целей в графе: B-1={len(b1_goals)}, B={len(b_goals)}")

    b1_vectors = await embedder.embed([name for _, name in b1_goals])
    b_vectors = await embedder.embed([name for _, name in b_goals])
    candidates = select_candidates(b1_goals, b_goals, b1_vectors, b_vectors, threshold)

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for c in candidates:
            writer.writerow(
                {
                    "goal_b1": c.goal_b1,
                    "goal_b1_name": c.goal_b1_name,
                    "goal_b": c.goal_b,
                    "goal_b_name": c.goal_b_name,
                    "similarity": c.similarity,
                    "confirmed": "",
                }
            )
    log.info(
        "candidates_written",
        file=str(csv_path),
        candidates=len(candidates),
        b1=len(b1_goals),
        b=len(b_goals),
    )


async def stage_apply(csv_path: Path) -> None:
    if not csv_path.exists():
        raise SystemExit(f"Нет файла кандидатов: {csv_path} — сначала --stage=propose")

    with csv_path.open() as f:
        rows = list(csv.DictReader(f))

    confirmed = [r for r in rows if r["confirmed"].strip().lower() in {"true", "1", "yes", "да"}]
    async with neo4j_client.session() as session:
        for row in confirmed:
            await session.run(
                """
                MATCH (child:Goal {goal_id: $child_id}), (parent:Goal {goal_id: $parent_id})
                MERGE (child)-[r:CONTRIBUTES_TO]->(parent)
                SET r.similarity = $similarity, r.confirmed_manually = true
                """,
                child_id=int(row["goal_b1"]),
                parent_id=int(row["goal_b"]),
                similarity=float(row["similarity"]),
            )
    log.info("links_applied", total_rows=len(rows), confirmed=len(confirmed))


async def main() -> None:
    parser = argparse.ArgumentParser(description="Связи CONTRIBUTES_TO между уровнями целей")
    parser.add_argument("--stage", choices=["propose", "apply"], required=True)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    args = parser.parse_args()

    if args.stage == "propose":
        await stage_propose(args.csv, args.threshold, default_embedder())
    else:
        await stage_apply(args.csv)
    await neo4j_client.close()


if __name__ == "__main__":
    asyncio.run(main())
