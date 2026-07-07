"""Интеграционные тесты трёх детекторов рассинхрона на синтетическом графе.

Тестовые узлы живут в диапазоне goal_id >= 9_000_000 и emp_code TEST_*,
создаются перед тестом и удаляются после — не мешают остальным данным.
"""

from collections.abc import AsyncIterator

import pytest

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer4_analytics.sync_detector import (
    LLMVerdict,
    find_conflicting_goals,
    find_duplicate_goals,
    find_orphan_goals,
)

BASE_ID = 9_000_000


class FakeEmbedder:
    """Вектор по словарю название → вектор; без API."""

    def __init__(self, table: dict[str, list[float]]) -> None:
        self._table = table

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # Неизвестным текстам — ортогональный «мусорный» вектор
        return [self._table.get(t, [0.0, 0.0, 0.0, 1.0]) for t in texts]


async def _run(query: str) -> None:
    await neo4j_client.execute_write(query)


@pytest.fixture
async def synthetic_graph(neo4j_available: bool) -> AsyncIterator[None]:
    await _run(f"""
        CREATE (b:Goal {{goal_id: {BASE_ID}, name: 'TEST Рост розницы', level: 'B'}})
        CREATE (linked:Goal {{goal_id: {BASE_ID + 1}, name: 'TEST Портфель вкладов', level: 'B-1'}})
        CREATE (orphan:Goal {{goal_id: {BASE_ID + 2}, name: 'TEST Осиротевшая цель', level: 'B-1'}})
        CREATE (dup:Goal {{goal_id: {BASE_ID + 3}, name: 'TEST Портфель вкладов (дубль)',
                           level: 'B-1'}})
        CREATE (linked)-[:CONTRIBUTES_TO]->(b)
        CREATE (dup)-[:CONTRIBUTES_TO]->(b)

        CREATE (m1:Manager {{emp_code: 'TEST_M1', full_name: 'TEST Первый'}})
        CREATE (m2:Manager {{emp_code: 'TEST_M2', full_name: 'TEST Второй'}})
        CREATE (m1)-[:OWNS_GOAL]->(linked)
        CREATE (m2)-[:OWNS_GOAL]->(orphan)
        CREATE (m2)-[:OWNS_GOAL]->(dup)

        // Конфликт: одна метрика (по имени), разная полярность, разные владельцы
        CREATE (kr1:KeyResult {{key_result_id: {BASE_ID + 10}, name: 'TEST КР1'}})
        CREATE (kr2:KeyResult {{key_result_id: {BASE_ID + 11}, name: 'TEST КР2'}})
        CREATE (met1:Metric {{metric_id: 'test_met_1', name: 'TEST Ставка привлечения',
                              polarity: 'higher_is_better'}})
        CREATE (met2:Metric {{metric_id: 'test_met_2', name: 'test ставка привлечения',
                              polarity: 'lower_is_better'}})
        CREATE (linked)-[:HAS_KEY_RESULT]->(kr1)-[:MEASURED_BY]->(met1)
        CREATE (orphan)-[:HAS_KEY_RESULT]->(kr2)-[:MEASURED_BY]->(met2)
    """)
    yield
    await _run(f"""
        MATCH (g:Goal) WHERE g.goal_id >= {BASE_ID} DETACH DELETE g
    """)
    await _run("""
        MATCH (n) WHERE n.emp_code STARTS WITH 'TEST_'
           OR n.metric_id STARTS WITH 'test_met_'
           OR (n:KeyResult AND n.key_result_id >= 9000000)
        DETACH DELETE n
    """)


async def test_orphans_found(synthetic_graph: None) -> None:
    orphans = [o for o in await find_orphan_goals() if o.goal_id >= BASE_ID]
    assert [o.goal_id for o in orphans] == [BASE_ID + 2]
    assert orphans[0].owner_name == "TEST Второй"
    assert orphans[0].metrics_count == 1


async def test_linked_goal_is_not_orphan(synthetic_graph: None) -> None:
    orphans = [o for o in await find_orphan_goals() if o.goal_id >= BASE_ID]
    assert BASE_ID + 1 not in [o.goal_id for o in orphans]


async def test_orphans_min_weight_filter(synthetic_graph: None) -> None:
    orphans = [o for o in await find_orphan_goals(min_weight=100) if o.goal_id >= BASE_ID]
    assert orphans == []  # у тестовой осиротевшей цели weight не задан


async def test_conflict_found_on_same_metric_different_polarity(synthetic_graph: None) -> None:
    conflicts = [c for c in await find_conflicting_goals() if c.goal_a.goal_id >= BASE_ID]
    assert len(conflicts) == 1
    c = conflicts[0]
    assert {c.goal_a.goal_id, c.goal_b.goal_id} == {BASE_ID + 1, BASE_ID + 2}
    assert {c.goal_a.polarity, c.goal_b.polarity} == {"higher_is_better", "lower_is_better"}
    assert {c.goal_a.owner_name, c.goal_b.owner_name} == {"TEST Первый", "TEST Второй"}


async def test_duplicates_no_verdict_without_arbiter(synthetic_graph: None) -> None:
    embedder = FakeEmbedder(
        {
            "TEST Портфель вкладов": [1.0, 0.0, 0.0, 0.0],
            "TEST Портфель вкладов (дубль)": [0.99, 0.14, 0.0, 0.0],
            "TEST Осиротевшая цель": [0.0, 1.0, 0.0, 0.0],
            "TEST Рост розницы": [0.0, 0.0, 1.0, 0.0],
        }
    )
    pairs = [p for p in await find_duplicate_goals(embedder) if p.goal_a.goal_id >= BASE_ID]
    assert len(pairs) == 1
    assert {pairs[0].goal_a.goal_id, pairs[0].goal_b.goal_id} == {BASE_ID + 1, BASE_ID + 3}
    assert pairs[0].llm_verdict is None


async def test_duplicates_with_arbiter_verdict(synthetic_graph: None) -> None:
    embedder = FakeEmbedder(
        {
            "TEST Портфель вкладов": [1.0, 0.0, 0.0, 0.0],
            "TEST Портфель вкладов (дубль)": [0.99, 0.14, 0.0, 0.0],
        }
    )

    async def arbiter(_a: str, _b: str) -> LLMVerdict:
        return LLMVerdict(
            is_duplicate=True, confidence=0.9, reason="совпадают", recommendation="merge"
        )

    pairs = [
        p
        for p in await find_duplicate_goals(embedder, arbiter=arbiter)
        if p.goal_a.goal_id >= BASE_ID
    ]
    assert pairs and pairs[0].llm_verdict is not None
    assert pairs[0].llm_verdict.is_duplicate is True


async def test_duplicates_across_levels_not_reported(synthetic_graph: None) -> None:
    # B-цель и B-1-цель с одинаковыми векторами — не дубль (разные уровни)
    embedder = FakeEmbedder(
        {
            "TEST Рост розницы": [1.0, 0.0, 0.0, 0.0],
            "TEST Портфель вкладов": [1.0, 0.0, 0.0, 0.0],
        }
    )
    pairs = [p for p in await find_duplicate_goals(embedder) if p.goal_a.goal_id >= BASE_ID]
    cross = [p for p in pairs if {p.goal_a.goal_id, p.goal_b.goal_id} == {BASE_ID, BASE_ID + 1}]
    assert cross == []
