"""Три детектора рассинхрона графа целей (T1.6).

1. find_orphan_goals    — цели B-1 без исходящего CONTRIBUTES_TO к уровню B.
2. find_conflicting_goals — пары целей разных владельцев с разной полярностью
   на одной (по имени) метрике.
3. find_duplicate_goals — семантические дубли внутри уровня: эмбеддинги
   названий + опциональный LLM-арбитраж.

Модели повторяют форму ответов API (docs/API.md) — слой API их не переупаковывает.
"""

from collections.abc import Awaitable, Callable

from pydantic import BaseModel

from app.layer2_extract.embeddings import Embedder, cosine_similarity_matrix
from app.layer3_graph.neo4j_client import neo4j_client

DUPLICATE_SIMILARITY_THRESHOLD = 0.90


class OrphanGoal(BaseModel):
    goal_id: int
    name: str | None
    owner_name: str | None
    owner_position: str | None
    weight: int | None
    level: str
    metrics_count: int


class ConflictSide(BaseModel):
    goal_id: int
    name: str | None
    owner_name: str | None
    polarity: str


class GoalConflict(BaseModel):
    metric_name: str
    goal_a: ConflictSide
    goal_b: ConflictSide


class DuplicateSide(BaseModel):
    goal_id: int
    name: str
    owner_name: str | None


class LLMVerdict(BaseModel):
    is_duplicate: bool
    confidence: float
    reason: str
    recommendation: str  # merge | keep_both | needs_discussion


class DuplicateGoalPair(BaseModel):
    goal_a: DuplicateSide
    goal_b: DuplicateSide
    cosine_similarity: float
    llm_verdict: LLMVerdict | None  # None — арбитр не запускался, нужно ревью


# Арбитр получает два названия целей и выносит вердикт.
DuplicateArbiter = Callable[[str, str], Awaitable[LLMVerdict]]


async def find_orphan_goals(
    child_level: str = "B-1",
    parent_level: str = "B",
    min_weight: int | None = None,
) -> list[OrphanGoal]:
    rows = await neo4j_client.execute_read(
        """
        MATCH (g:Goal {level: $child_level})
        WHERE NOT (g)-[:CONTRIBUTES_TO]->(:Goal {level: $parent_level})
          AND ($min_weight IS NULL OR g.weight >= $min_weight)
        OPTIONAL MATCH (m:Manager)-[:OWNS_GOAL]->(g)
        OPTIONAL MATCH (g)-[:HAS_KEY_RESULT|MEASURED_BY*1..2]->(met:Metric)
        RETURN g.goal_id AS goal_id, g.name AS name, g.level AS level,
               g.weight AS weight, m.full_name AS owner_name,
               m.position AS owner_position, count(DISTINCT met) AS metrics_count
        ORDER BY g.goal_id
        """,
        child_level=child_level,
        parent_level=parent_level,
        min_weight=min_weight,
    )
    return [OrphanGoal(**row) for row in rows]


async def find_conflicting_goals() -> list[GoalConflict]:
    # Метрики сопоставляются по нормализованному имени: узлы Metric уникальны
    # на каждый КР, «одна метрика» в разных целях = одно и то же имя.
    # TODO: продуктовое решение — обсудить с командой: откуда берётся polarity
    # у Metric (в Excel-выгрузке её нет; пока детектор работает только по
    # узлам, где полярность проставлена).
    rows = await neo4j_client.execute_read(
        """
        MATCH (m1:Manager)-[:OWNS_GOAL]->(g1:Goal),
              (g1)-[:HAS_KEY_RESULT|MEASURED_BY*1..2]->(met1:Metric),
              (m2:Manager)-[:OWNS_GOAL]->(g2:Goal),
              (g2)-[:HAS_KEY_RESULT|MEASURED_BY*1..2]->(met2:Metric)
        WHERE g1.goal_id < g2.goal_id
          AND m1.emp_code <> m2.emp_code
          AND toLower(trim(met1.name)) = toLower(trim(met2.name))
          AND met1.polarity IS NOT NULL AND met2.polarity IS NOT NULL
          AND met1.polarity <> met2.polarity
        RETURN met1.name AS metric_name,
               g1.goal_id AS a_id, g1.name AS a_name,
               met1.polarity AS a_polarity, m1.full_name AS a_owner,
               g2.goal_id AS b_id, g2.name AS b_name,
               met2.polarity AS b_polarity, m2.full_name AS b_owner
        ORDER BY a_id, b_id
        """
    )
    return [
        GoalConflict(
            metric_name=row["metric_name"],
            goal_a=ConflictSide(
                goal_id=row["a_id"],
                name=row["a_name"],
                owner_name=row["a_owner"],
                polarity=row["a_polarity"],
            ),
            goal_b=ConflictSide(
                goal_id=row["b_id"],
                name=row["b_name"],
                owner_name=row["b_owner"],
                polarity=row["b_polarity"],
            ),
        )
        for row in rows
    ]


async def find_duplicate_goals(
    embedder: Embedder,
    threshold: float = DUPLICATE_SIMILARITY_THRESHOLD,
    arbiter: DuplicateArbiter | None = None,
) -> list[DuplicateGoalPair]:
    """Дубли ищутся внутри одного уровня: похожие цели соседних уровней —
    это нормальная декомпозиция (CONTRIBUTES_TO), а не рассинхрон."""
    rows = await neo4j_client.execute_read(
        """
        MATCH (g:Goal) WHERE g.name IS NOT NULL
        OPTIONAL MATCH (m:Manager)-[:OWNS_GOAL]->(g)
        RETURN g.goal_id AS goal_id, g.name AS name, g.level AS level,
               m.full_name AS owner ORDER BY g.goal_id
        """
    )
    pairs: list[DuplicateGoalPair] = []
    for level in sorted({row["level"] for row in rows}):
        goals = [row for row in rows if row["level"] == level]
        if len(goals) < 2:
            continue
        vectors = await embedder.embed([g["name"] for g in goals])
        sim = cosine_similarity_matrix(vectors, vectors)
        for i in range(len(goals)):
            for j in range(i + 1, len(goals)):
                if sim[i, j] < threshold:
                    continue
                verdict = (
                    await arbiter(goals[i]["name"], goals[j]["name"]) if arbiter else None
                )
                pairs.append(
                    DuplicateGoalPair(
                        goal_a=DuplicateSide(
                            goal_id=goals[i]["goal_id"],
                            name=goals[i]["name"],
                            owner_name=goals[i]["owner"],
                        ),
                        goal_b=DuplicateSide(
                            goal_id=goals[j]["goal_id"],
                            name=goals[j]["name"],
                            owner_name=goals[j]["owner"],
                        ),
                        cosine_similarity=round(float(sim[i, j]), 4),
                        llm_verdict=verdict,
                    )
                )
    return sorted(pairs, key=lambda p: -p.cosine_similarity)
