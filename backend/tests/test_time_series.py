"""Интеграционный тест тайм-серий: синтетические сигналы → точки → DataFrame."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client
from app.layer4_analytics.time_series import build_series, refresh_time_series

THEME = "test_ts_theme"


@pytest.fixture
async def ts_graph(neo4j_available: bool) -> AsyncIterator[None]:
    await neo4j_client.execute_write(
        f"""
        CREATE (t:MarketTheme {{slug: '{THEME}', name: 'TS Тест'}})
        CREATE (src1:Source {{url: 'https://x/ts-test-1', source_type: 'industry_media',
                              credibility: 0.8}})
        CREATE (src2:Source {{url: 'https://x/ts-test-2', source_type: 'official_press',
                              credibility: 1.0}})
        CREATE (c1:Competitor {{canonical_name: 'ts-тест конкурент 1'}})
        CREATE (c2:Competitor {{canonical_name: 'ts-тест конкурент 2'}})
        WITH t, src1, src2, c1, c2
        UNWIND [
          {{d: date('2026-05-03'), src: 'a', comp: 1}},
          {{d: date('2026-05-15'), src: 'a', comp: 2}},
          {{d: date('2026-06-02'), src: 'a', comp: 1}},
          {{d: date('2026-06-20'), src: 'b', comp: 1}},
          {{d: date('2026-07-01'), src: 'b', comp: 2}}
        ] AS row
        CREATE (sig:Signal {{signal_id: 'ts-test-' + toString(row.d) + row.src,
                             type: 'rate_change', date: row.d,
                             source_url: 'https://x/ts-test-doc',
                             sentiment: 'aggressive_move', raw_snippet: 'ts',
                             theme_slugs: ['{THEME}']}})
        CREATE (sig)-[:BELONGS_TO_THEME]->(t)
        WITH sig, row, src1, src2, c1, c2
        FOREACH (_ IN CASE WHEN row.src = 'a' THEN [1] ELSE [] END |
          CREATE (sig)-[:CAME_FROM]->(src1))
        FOREACH (_ IN CASE WHEN row.src = 'b' THEN [1] ELSE [] END |
          CREATE (sig)-[:CAME_FROM]->(src2))
        FOREACH (_ IN CASE WHEN row.comp = 1 THEN [1] ELSE [] END |
          CREATE (sig)-[:MENTIONS]->(c1))
        FOREACH (_ IN CASE WHEN row.comp = 2 THEN [1] ELSE [] END |
          CREATE (sig)-[:MENTIONS]->(c2))
        """
    )
    yield
    await neo4j_client.execute_write(
        """
        MATCH (n)
        WHERE n.slug = $theme OR n.signal_id STARTS WITH 'ts-test-'
           OR (n.url IS NOT NULL AND n.url STARTS WITH 'https://x/ts-test')
           OR (n.canonical_name IS NOT NULL AND n.canonical_name STARTS WITH 'ts-тест')
        DETACH DELETE n
        """,
        theme=THEME,
    )
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM time_series_points WHERE theme_slug = :t"), {"t": THEME}
        )


async def test_refresh_and_build_series(ts_graph: None) -> None:
    points = await refresh_time_series(THEME)
    assert points == 4  # (май, industry), (июнь, industry), (июнь, official), (июль, official)

    series = await build_series(THEME, window_months=6)
    assert list(series.columns) == [
        "month", "mention_count", "mention_share", "sentiment_avg",
        "unique_players", "source_coverage", "new_players_rate",
    ]
    by_month = series.set_index(series["month"].dt.strftime("%Y-%m"))
    assert by_month.loc["2026-05", "mention_count"] == 2
    assert by_month.loc["2026-06", "mention_count"] == 2
    assert by_month.loc["2026-06", "source_coverage"] == 2  # два типа источников
    assert by_month.loc["2026-07", "mention_count"] == 1
    # A6: оба конкурента впервые упомянуты в мае — в мае оба «новые» (1.0)
    assert by_month.loc["2026-05", "new_players_rate"] == 1.0

    # Идемпотентность upsert
    assert await refresh_time_series(THEME) == 4


THEME_EXCLUDED = "test_ts_theme_excluded"


@pytest.fixture
async def ts_graph_with_excluded(neo4j_available: bool) -> AsyncIterator[None]:
    """Один нормальный сигнал + один is_duplicate_of + один excluded_from_timeseries
    в одном месяце (A2→A3): оба не должны попасть в mention_count."""
    await neo4j_client.execute_write(
        f"""
        CREATE (t:MarketTheme {{slug: '{THEME_EXCLUDED}', name: 'TS Excl Тест'}})
        CREATE (sig1:Signal {{signal_id: 'ts-excl-test-keep', type: 'rate_change',
            date: date('2026-05-03'), source_url: 'https://x/ts-excl-test-1',
            sentiment: 'neutral', raw_snippet: 'ts', theme_slugs: ['{THEME_EXCLUDED}']}})
        CREATE (sig2:Signal {{signal_id: 'ts-excl-test-dup', type: 'rate_change',
            date: date('2026-05-10'), source_url: 'https://x/ts-excl-test-2',
            sentiment: 'neutral', raw_snippet: 'ts', theme_slugs: ['{THEME_EXCLUDED}'],
            is_duplicate_of: 'ts-excl-test-keep'}})
        CREATE (sig3:Signal {{signal_id: 'ts-excl-test-lowconf', type: 'rate_change',
            date: date('2026-05-15'), source_url: 'https://x/ts-excl-test-3',
            sentiment: 'neutral', raw_snippet: 'ts', theme_slugs: ['{THEME_EXCLUDED}'],
            excluded_from_timeseries: true}})
        CREATE (sig1)-[:BELONGS_TO_THEME]->(t)
        CREATE (sig2)-[:BELONGS_TO_THEME]->(t)
        CREATE (sig3)-[:BELONGS_TO_THEME]->(t)
        """
    )
    yield
    await neo4j_client.execute_write(
        """
        MATCH (n)
        WHERE n.slug = $theme OR n.signal_id STARTS WITH 'ts-excl-test-'
        DETACH DELETE n
        """,
        theme=THEME_EXCLUDED,
    )
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM time_series_points WHERE theme_slug = :t"),
            {"t": THEME_EXCLUDED},
        )


async def test_refresh_excludes_duplicates_and_low_confidence(
    ts_graph_with_excluded: None,
) -> None:
    points = await refresh_time_series(THEME_EXCLUDED)
    assert points == 1  # только май, только sig1 — sig2/sig3 отфильтрованы

    series = await build_series(THEME_EXCLUDED, window_months=6)
    by_month = series.set_index(series["month"].dt.strftime("%Y-%m"))
    assert by_month.loc["2026-05", "mention_count"] == 1
