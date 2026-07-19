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


# ---------- Часть B: сценарий с регулятором (ключевая ставка ЦБ) ----------

REGULATORY_SIGNAL_ID = "test-scoring-regulatory-0001"


@pytest.fixture
async def regulatory_graph(neo4j_available: bool) -> AsyncIterator[None]:
    """Реальный продукт «потребительский кредит» (owner=OwnCompany) уже есть
    в графе — не создаём конфликтующий дубль (уникальность Product по
    canonical_name+owner), а точечно пристёгиваем тестовую цель к нему
    отдельным CONTRIBUTES_TO, не трогая существующие связи узла."""
    await neo4j_client.execute_write(
        f"""
        CREATE (sig:Signal {{signal_id: '{REGULATORY_SIGNAL_ID}', type: 'regulatory',
            date: date('2026-07-17'), source_url: 'https://x/test-scoring-regulatory',
            sentiment: 'neutral', raw_snippet: 'ЦБ повысил ключевую ставку до 19%',
            theme_slugs: []}})
        CREATE (src:Source {{url: 'https://x/feed-test-scoring-regulatory',
            source_type: 'regulator_press', credibility: 1.0}})
        CREATE (sig)-[:CAME_FROM]->(src)
        CREATE (reg:Regulator {{canonical_name: 'тестскоринг ЦБ РФ'}})
        CREATE (fact:NumericFact {{uuid: 'test-scoring-regulatory-fact', value: 19.0,
            unit: '%', kind: 'key_rate'}})
        CREATE (goal:Goal {{goal_id: {GOAL_ID + 1}, name: 'тестскоринг цель регулятор',
            level: 'B-1'}})
        CREATE (sig)-[:MENTIONS]->(reg)
        CREATE (sig)-[:MENTIONS]->(fact)
        CREATE (reg)-[:SET_RATE]->(fact)
        WITH goal
        MATCH (p:Product {{canonical_name: 'потребительский кредит', owner: 'OwnCompany'}})
        CREATE (p)-[:CONTRIBUTES_TO]->(goal)
        """
    )
    yield
    await neo4j_client.execute_write(
        f"""
        MATCH (p:Product {{canonical_name: 'потребительский кредит', owner: 'OwnCompany'}})
              -[r:CONTRIBUTES_TO]->(g:Goal {{goal_id: {GOAL_ID + 1}}})
        DELETE r
        """
    )
    await neo4j_client.execute_write(
        """
        MATCH (n)
        WHERE (n.canonical_name IS NOT NULL AND n.canonical_name STARTS WITH 'тестскоринг')
           OR (n.name IS NOT NULL AND toString(n.name) STARTS WITH 'тестскоринг')
           OR n.signal_id = $sig OR n.uuid = 'test-scoring-regulatory-fact'
           OR (n.url IS NOT NULL AND n.url CONTAINS 'test-scoring-regulatory')
        DETACH DELETE n
        """,
        sig=REGULATORY_SIGNAL_ID,
    )


async def test_score_signal_regulatory_opportunity_end_to_end(
    regulatory_graph: None,
) -> None:
    """Сквозной прогон сценария с регулятором (Часть B): score_signal должен
    найти путь через macro-обогащение (не через рёбра — их для этой пары нет)
    и вернуть impact_nature=opportunity для потребкредита, без конкурента."""
    threats = await score_signal(REGULATORY_SIGNAL_ID, now=date(2026, 7, 17))

    ours = [t for t in threats if t.goal_id == GOAL_ID + 1]
    assert len(ours) == 1
    t = ours[0]
    assert t.competitor is None
    assert t.regulator == "тестскоринг ЦБ РФ"
    assert t.our_product == "потребительский кредит"
    assert t.impact_nature == "opportunity"
    assert t.impact > 0
