"""Интеграционный тест score_signal: синтетический путь сигнал→цель в Neo4j."""

from collections.abc import AsyncIterator
from datetime import date

import pytest

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer4_analytics.tactical_scorer import score_signal

SIGNAL_ID = "test-scoring-signal-0001"
GOAL_ID = 9_100_000


@pytest.fixture
async def scoring_graph(neo4j_available: bool) -> AsyncIterator[None]:
    await neo4j_client.execute_write(
        f"""
        CREATE (sig:Signal {{signal_id: '{SIGNAL_ID}', type: 'rate_change',
            date: date('2026-07-06'), source_url: 'https://x/test-scoring',
            sentiment: 'aggressive_move', raw_snippet: 'тестскоринг ставка 18',
            theme_slugs: ['deposit_rates_competition']}})
        CREATE (src:Source {{url: 'https://x/feed-test-scoring',
            source_type: 'industry_media', credibility: 0.8}})
        CREATE (sig)-[:CAME_FROM]->(src)
        CREATE (comp:Competitor {{canonical_name: 'тестскоринг конкурент'}})
        CREATE (cprod:Product {{canonical_name: 'тестскоринг счет конкурента',
            owner: 'тестскоринг конкурент'}})
        CREATE (fact:NumericFact {{uuid: 'test-scoring-fact', value: 18.0, unit: '%',
            kind: 'rate'}})
        CREATE (seg:Segment {{name: 'тестскоринг сегмент'}})
        CREATE (our:Product {{canonical_name: 'тестскоринг наш счет', owner: 'OwnCompany',
            rate: 14.0, polarity: 'higher_is_threat', margin: 0.02}})
        CREATE (sub:Product {{canonical_name: 'тестскоринг наш вклад', owner: 'OwnCompany',
            rate: 12.0, polarity: 'higher_is_threat', margin: 0.03}})
        CREATE (goal:Goal {{goal_id: {GOAL_ID}, name: 'тестскоринг цель', level: 'B-1'}})
        CREATE (sig)-[:MENTIONS]->(comp)
        CREATE (comp)-[:LAUNCHED]->(cprod)
        CREATE (cprod)-[:HAS_RATE]->(fact)
        CREATE (cprod)-[:TARGETS]->(seg)
        CREATE (our)-[:TARGETS]->(seg)
        CREATE (our)-[:SUBSTITUTES]->(sub)
        CREATE (our)-[:CONTRIBUTES_TO]->(goal)
        """
    )
    yield
    await neo4j_client.execute_write(
        """
        MATCH (n)
        WHERE (n.canonical_name IS NOT NULL AND n.canonical_name STARTS WITH 'тестскоринг')
           OR (n.name IS NOT NULL AND toString(n.name) STARTS WITH 'тестскоринг')
           OR n.signal_id = $sig OR n.uuid = 'test-scoring-fact'
           OR (n.url IS NOT NULL AND n.url CONTAINS 'test-scoring')
        DETACH DELETE n
        """,
        sig=SIGNAL_ID,
    )


async def test_score_signal_full_path(scoring_graph: None) -> None:
    threats = await score_signal(SIGNAL_ID, now=date(2026, 7, 7))

    assert len(threats) == 1
    t = threats[0]
    assert t.goal_id == GOAL_ID
    assert t.competitor == "тестскоринг конкурент"
    assert t.our_product == "тестскоринг наш счет"
    assert t.competitor_value == 18.0

    # Impact: (18-14)/5 = 0.8; proximity: путь из 5 рёбер → 1/1.6
    assert t.impact == 0.8
    assert t.credibility == 0.8
    assert round(t.proximity, 4) == round(1 / 1.6, 4)
    assert 0.9 < t.freshness <= 1.0

    # Score = 0.4·0.8 + 0.2·fresh + 0.2·0.8 + 0.2·0.625 ≈ 0.8 → выше порога 0.6
    assert t.score > 0.6
    assert t.passed_threshold

    # Портфель: замещаемый вклад маржинальнее — но чистый эффект положительный
    assert t.portfolio is not None
    assert t.portfolio.substitutes == ["тестскоринг наш вклад"]
    assert t.portfolio.net_effect == 0.8


async def test_score_signal_unknown_returns_empty(neo4j_available: bool) -> None:
    assert await score_signal("no-such-signal") == []


async def test_score_signal_stale_never_passes_despite_high_score(
    scoring_graph: None,
) -> None:
    """Тот же сигнал (impact=0.8, реально высокий score), но оцененный почти
    полгода спустя — ровно сценарий, поднятый техлидом на реальной карточке
    Дом.РФ: большой разрыв ставок не должен маскировать возраст новости."""
    threats = await score_signal(SIGNAL_ID, now=date(2027, 1, 1))  # ~179 дней спустя

    assert len(threats) == 1
    t = threats[0]
    assert t.impact == 0.8  # тот же большой разрыв, что и в свежем тесте
    assert t.stale is True
    assert t.passed_threshold is False  # несмотря на большой impact
