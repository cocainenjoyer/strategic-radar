"""Тайм-серии тем для стратегического контура (T3.4).

refresh_time_series() агрегирует сигналы из Neo4j по месяцам и типам
источников и складывает точки в PostgreSQL time_series_points (upsert).
build_series() возвращает DataFrame для тренд-тестов.
"""

from datetime import date

import pandas as pd
import structlog
from sqlalchemy import text

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()

# Числовое представление тональности для sentiment_avg.
# TODO: продуктовое решение — обсудить с командой шкалу (сейчас: агрессия
# конкурентов -1, возможность для нас +1).
SENTIMENT_SCORE = {
    "aggressive_move": -1.0,
    "defensive_move": -0.3,
    "neutral": 0.0,
    "opportunity": 1.0,
}

_THEME_MONTHLY = """
MATCH (sig:Signal)-[:BELONGS_TO_THEME]->(:MarketTheme {slug: $slug})
OPTIONAL MATCH (sig)-[:CAME_FROM]->(src:Source)
OPTIONAL MATCH (sig)-[:MENTIONS]->(c:Competitor)
WITH sig, coalesce(src.source_type, 'unknown') AS source_type,
     collect(DISTINCT c.canonical_name) AS players
RETURN toString(date.truncate('month', sig.date)) AS month,
       source_type,
       count(DISTINCT sig) AS mention_count,
       avg(CASE sig.sentiment
             WHEN 'aggressive_move' THEN -1.0
             WHEN 'defensive_move' THEN -0.3
             WHEN 'neutral' THEN 0.0
             WHEN 'opportunity' THEN 1.0
           END) AS sentiment_avg,
       size(apoc.coll.toSet(apoc.coll.flatten(collect(players)))) AS unique_players
ORDER BY month
"""

_TOTAL_MONTHLY = """
MATCH (sig:Signal)
OPTIONAL MATCH (sig)-[:CAME_FROM]->(src:Source)
RETURN toString(date.truncate('month', sig.date)) AS month,
       coalesce(src.source_type, 'unknown') AS source_type,
       count(DISTINCT sig) AS total_count
"""

_UPSERT = text(
    """
    INSERT INTO time_series_points
      (theme_slug, month, source_type, mention_count, mention_share,
       sentiment_avg, unique_players)
    VALUES
      (:theme_slug, :month, :source_type, :mention_count, :mention_share,
       :sentiment_avg, :unique_players)
    ON CONFLICT (theme_slug, month, source_type) DO UPDATE SET
      mention_count = EXCLUDED.mention_count,
      mention_share = EXCLUDED.mention_share,
      sentiment_avg = EXCLUDED.sentiment_avg,
      unique_players = EXCLUDED.unique_players
    """
)


async def refresh_time_series(theme_slug: str) -> int:
    """Пересчитывает точки темы из графа. Возвращает число точек."""
    theme_rows = await neo4j_client.execute_read(_THEME_MONTHLY, slug=theme_slug)
    total_rows = await neo4j_client.execute_read(_TOTAL_MONTHLY)
    totals = {(r["month"], r["source_type"]): r["total_count"] for r in total_rows}

    points = []
    for row in theme_rows:
        key = (row["month"], row["source_type"])
        total = totals.get(key, 0)
        points.append(
            {
                "theme_slug": theme_slug,
                "month": date.fromisoformat(f"{row['month'][:7]}-01"),
                "source_type": row["source_type"],
                "mention_count": row["mention_count"],
                "mention_share": row["mention_count"] / total if total else None,
                "sentiment_avg": row["sentiment_avg"],
                "unique_players": row["unique_players"],
            }
        )

    if points:
        async with postgres_client.engine.begin() as conn:
            for point in points:
                await conn.execute(_UPSERT, point)
    log.info("time_series_refreshed", theme=theme_slug, points=len(points))
    return len(points)


_SELECT_SERIES = text(
    """
    SELECT month, source_type, mention_count, mention_share,
           sentiment_avg, unique_players
    FROM time_series_points
    WHERE theme_slug = :theme_slug
      AND month >= (CAST(:up_to AS DATE) - make_interval(months => :window_months))
      AND month <= CAST(:up_to AS DATE)
    ORDER BY month
    """
)


async def build_series(
    theme_slug: str, window_months: int = 24, up_to: date | None = None
) -> pd.DataFrame:
    """Помесячная серия темы, агрегированная по всем типам источников.

    Колонки: month, mention_count, mention_share, sentiment_avg,
    unique_players, source_coverage. Пропущенные месяцы заполняются нулями —
    отсутствие упоминаний тоже сигнал для тренд-теста.
    up_to — граница «по состоянию на дату» для ретро-валидации (T3.11).
    """
    df = await _fetch_points(theme_slug, window_months, up_to)
    if df.empty:
        return df
    grouped = (
        df.groupby("month")
        .agg(
            mention_count=("mention_count", "sum"),
            mention_share=("mention_share", "mean"),
            sentiment_avg=("sentiment_avg", "mean"),
            unique_players=("unique_players", "max"),
            source_coverage=("source_type", "nunique"),
        )
        .reset_index()
    )
    full_index = pd.period_range(
        grouped["month"].min(), grouped["month"].max(), freq="M"
    ).to_timestamp()
    grouped = (
        grouped.set_index("month")
        .reindex(full_index, fill_value=0)
        .rename_axis("month")
        .reset_index()
    )
    return grouped


async def build_series_by_source(
    theme_slug: str, window_months: int = 24, up_to: date | None = None
) -> dict[str, pd.DataFrame]:
    """Серии по каждому типу источника отдельно — для SourceAgreement."""
    df = await _fetch_points(theme_slug, window_months, up_to)
    if df.empty:
        return {}
    return {
        str(source_type): group.sort_values("month").reset_index(drop=True)
        for source_type, group in df.groupby("source_type")
    }


async def _fetch_points(
    theme_slug: str, window_months: int, up_to: date | None = None
) -> pd.DataFrame:
    async with postgres_client.engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    _SELECT_SERIES,
                    {
                        "theme_slug": theme_slug,
                        "window_months": window_months,
                        "up_to": up_to or date.today(),
                    },
                )
            )
            .mappings()
            .all()
        )
    df = pd.DataFrame([dict(r) for r in rows])
    if not df.empty:
        df["month"] = pd.to_datetime(df["month"])
    return df
