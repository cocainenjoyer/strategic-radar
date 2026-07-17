"""Интеграционный тест rebuild_time_series (A3): полный wipe+rebuild по теме,
но не трогает темы без сигналов в графе (демо-данные, заведённые напрямую)."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client
from scripts.rebuild_time_series import rebuild_main

THEME_WITH_SIGNAL = "test_rebuild_theme_signal"
THEME_NO_SIGNAL = "test_rebuild_theme_demo"


@pytest.fixture
async def rebuild_graph(neo4j_available: bool) -> AsyncIterator[None]:
    await neo4j_client.execute_write(
        f"""
        CREATE (t1:MarketTheme {{slug: '{THEME_WITH_SIGNAL}', name: 'Rebuild Тест'}})
        CREATE (t2:MarketTheme {{slug: '{THEME_NO_SIGNAL}', name: 'Rebuild Демо'}})
        CREATE (sig:Signal {{signal_id: 'rebuild-test-sig', type: 'rate_change',
            date: date('2026-05-05'), source_url: 'https://x/rebuild-test',
            sentiment: 'neutral', raw_snippet: 'тест', theme_slugs: ['{THEME_WITH_SIGNAL}']}})
        CREATE (sig)-[:BELONGS_TO_THEME]->(t1)
        """
    )
    # "Ручные" данные темы без единого сигнала — как demo_deposit_rates
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO time_series_points "
                "(theme_slug, month, source_type, mention_count) "
                "VALUES (:slug, '2026-01-01', 'manual', 42)"
            ),
            {"slug": THEME_NO_SIGNAL},
        )
    yield
    await neo4j_client.execute_write(
        """
        MATCH (n) WHERE n.slug IN [$t1, $t2] OR n.signal_id = 'rebuild-test-sig'
        DETACH DELETE n
        """,
        t1=THEME_WITH_SIGNAL,
        t2=THEME_NO_SIGNAL,
    )
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM time_series_points WHERE theme_slug IN (:t1, :t2)"),
            {"t1": THEME_WITH_SIGNAL, "t2": THEME_NO_SIGNAL},
        )


async def test_rebuild_only_touches_themes_with_signals(rebuild_graph: None) -> None:
    result = await rebuild_main()
    assert result["themes"] >= 1

    async with postgres_client.engine.connect() as conn:
        signal_rows = (
            await conn.execute(
                text("SELECT mention_count FROM time_series_points WHERE theme_slug = :t"),
                {"t": THEME_WITH_SIGNAL},
            )
        ).all()
        demo_rows = (
            await conn.execute(
                text("SELECT mention_count FROM time_series_points WHERE theme_slug = :t"),
                {"t": THEME_NO_SIGNAL},
            )
        ).all()

    assert len(signal_rows) == 1
    assert signal_rows[0][0] == 1

    # Тема без сигналов не тронута — "ручная" строка с mention_count=42 цела
    assert len(demo_rows) == 1
    assert demo_rows[0][0] == 42
