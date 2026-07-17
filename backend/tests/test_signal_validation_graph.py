"""Интеграционный тест validate_and_flag: дедуп по-настоящему в Neo4j (A2)."""

from collections.abc import AsyncIterator

import pytest

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer4_analytics.signal_validation import validate_and_flag

SIG_LESS_CREDIBLE = "test-validation-signal-less"
SIG_MORE_CREDIBLE = "test-validation-signal-more"


@pytest.fixture
async def duplicate_pair_graph(neo4j_available: bool) -> AsyncIterator[None]:
    await neo4j_client.execute_write(
        f"""
        CREATE (comp:Competitor {{canonical_name: 'тествалидация конкурент'}})
        CREATE (prod:Product {{canonical_name: 'тествалидация продукт',
            owner: 'тествалидация конкурент'}})
        CREATE (comp)-[:LAUNCHED]->(prod)
        CREATE (src_weak:Source {{url: 'https://x/test-validation-weak',
            source_type: 'industry_media', credibility: 0.5}})
        CREATE (src_strong:Source {{url: 'https://x/test-validation-strong',
            source_type: 'official_press', credibility: 1.0}})
        CREATE (sig1:Signal {{signal_id: '{SIG_LESS_CREDIBLE}', type: 'rate_change',
            date: date('2026-07-06'), source_url: 'https://x/test-validation-1',
            sentiment: 'aggressive_move', raw_snippet: 'тест', theme_slugs: [],
            theme_confidence: 0.9}})
        CREATE (sig2:Signal {{signal_id: '{SIG_MORE_CREDIBLE}', type: 'rate_change',
            date: date('2026-07-08'), source_url: 'https://x/test-validation-2',
            sentiment: 'aggressive_move', raw_snippet: 'тест', theme_slugs: [],
            theme_confidence: 0.9}})
        CREATE (sig1)-[:MENTIONS]->(comp)
        CREATE (sig1)-[:CAME_FROM]->(src_weak)
        CREATE (sig2)-[:MENTIONS]->(comp)
        CREATE (sig2)-[:CAME_FROM]->(src_strong)
        """
    )
    yield
    await neo4j_client.execute_write(
        """
        MATCH (n)
        WHERE (n.canonical_name IS NOT NULL AND n.canonical_name CONTAINS 'тествалидация')
           OR n.signal_id IN [$s1, $s2]
           OR (n.url IS NOT NULL AND n.url CONTAINS 'test-validation')
        DETACH DELETE n
        """,
        s1=SIG_LESS_CREDIBLE,
        s2=SIG_MORE_CREDIBLE,
    )


async def test_validate_and_flag_marks_less_credible_as_duplicate(
    duplicate_pair_graph: None,
) -> None:
    await validate_and_flag(SIG_LESS_CREDIBLE)
    result_strong = await validate_and_flag(SIG_MORE_CREDIBLE)

    # Второй вызов пересчитывает группу целиком — обе записи актуальны.
    assert result_strong.is_duplicate_of is None
    assert result_strong.excluded_from_timeseries is False

    rows = await neo4j_client.execute_read(
        "MATCH (sig:Signal {signal_id: $id}) "
        "RETURN sig.is_duplicate_of AS is_duplicate_of, "
        "sig.excluded_from_timeseries AS excluded",
        id=SIG_LESS_CREDIBLE,
    )
    assert rows[0]["is_duplicate_of"] == SIG_MORE_CREDIBLE
    assert rows[0]["excluded"] is False

    rows = await neo4j_client.execute_read(
        "MATCH (sig:Signal {signal_id: $id}) RETURN sig.is_duplicate_of AS is_duplicate_of",
        id=SIG_MORE_CREDIBLE,
    )
    assert rows[0]["is_duplicate_of"] is None
