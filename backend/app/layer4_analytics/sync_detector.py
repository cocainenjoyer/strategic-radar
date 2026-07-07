"""Три детектора рассинхрона графа целей (T1.6).

1. find_orphan_goals    — цели B-1 без исходящего CONTRIBUTES_TO к уровню B.
2. find_conflicting_goals — пары целей разных владельцев с разной полярностью
   на одной (по имени) метрике.
3. find_duplicate_goals — семантические дубли внутри уровня: эмбеддинги
   названий + опциональный LLM-арбитраж.

Все функции возвращают Pydantic-модели, готовые для API/UI.
"""

from collections.abc import Awaitable, Callable

from pydantic import BaseModel

from app.layer2_extract.embeddings import Embedder, cosine_similarity_matrix
from app.layer3_graph.neo4j_client import neo4j_client

DUPLICATE_SIMILARITY_THRESHOLD = 0.90

# Арбитр получает два названия целей, отвечает: дубль или нет.
DuplicateArbiter = Callable[[str, str], Awaitable[bool]]


class OrphanGoal(BaseModel):
    goal_id: int
    name: str | None
    level: str
    weight: int | None
    owner_name: str | None
    owner_position: str | None
    department: str | None


class GoalConflict(BaseModel):
    metric_name: str
    goal_a_id: int
    goal_a_name: str | None
    polarity_a: str
    owner_a: str | None
    goal_b_id: int
    goal_b_name: str | None
    polarity_b: str
    owner_b: str | None


class DuplicateGoalPair(BaseModel):
    goal_a_id: int
    goal_a_name: str
    owner_a: str | None
    goal_b_id: int
    goal_b_name: str
    owner_b: str | None
    level: str
    similarity: float
    verdict: str  # duplicate | not_duplicate | needs_review


async def find_orphan_goals(
    child_level: str = "B-1", parent_level: str = "B"
) -> list[OrphanGoal]:
    rows = await neo4j_client.execute_read(
        """
        MATCH (g:Goal {level: $child_level})
        WHERE NOT (g)-[:CONTRIBUTES_TO]->(:Goal {level: $parent_level})
        OPTIONAL MATCH (m:Manager)-[:OWNS_GOAL]->(g)
        RETURN g.goal_id AS goal_id, g.name AS name, g.level AS level,
               g.weight AS weight, m.full_name AS owner_name,
               m.position AS owner_position, m.department AS department
        ORDER BY g.goal_id
        """,
        child_level=child_level,
        parent_level=parent_level,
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
               g1.goal_id AS goal_a_id, g1.name AS goal_a_name,
               met1.polarity AS polarity_a, m1.full_name AS owner_a,
               g2.goal_id AS goal_b_id, g2.name AS goal_b_name,
               met2.polarity AS polarity_b, m2.full_name AS owner_b
        ORDER BY goal_a_id, goal_b_id
        """
    )
    return [GoalConflict(**row) for row in rows]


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
                if arbiter is None:
                    verdict = "needs_review"
                else:
                    is_dup = await arbiter(goals[i]["name"], goals[j]["name"])
                    verdict = "duplicate" if is_dup else "not_duplicate"
                pairs.append(
                    DuplicateGoalPair(
                        goal_a_id=goals[i]["goal_id"],
                        goal_a_name=goals[i]["name"],
                        owner_a=goals[i]["owner"],
                        goal_b_id=goals[j]["goal_id"],
                        goal_b_name=goals[j]["name"],
                        owner_b=goals[j]["owner"],
                        level=level,
                        similarity=round(float(sim[i, j]), 4),
                        verdict=verdict,
                    )
                )
    return sorted(pairs, key=lambda p: -p.similarity)
