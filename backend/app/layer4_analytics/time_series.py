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

# A6: доля новых игроков — не входит в формулу TrendStrength на этой итерации,
# только считается и сохраняется для досье и будущей калибровки.
NEW_PLAYERS_WINDOW_MONTHS = 3


def _shift_months(d: date, delta: int) -> date:
    month_index = d.month - 1 + delta
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, 1)


def first_seen_months(month_player_pairs: list[tuple[str, str]]) -> dict[str, str]:
    """{конкурент: самый ранний месяц упоминания в теме} из (месяц, конкурент)."""
    first: dict[str, str] = {}
    for month, competitor in sorted(month_player_pairs):
        first.setdefault(competitor, month)
    return first


def compute_new_players_rate(
    first_seen: dict[str, str],
    as_of_month: str,
    window_months: int = NEW_PLAYERS_WINDOW_MONTHS,
) -> float:
    """Доля игроков, впервые замеченных в теме за последние window_months
    месяцев (включая as_of_month), среди всех уникальных игроков темы по
    as_of_month включительно (A6). 0.0, если игроков ещё не было вовсе.

    first_seen: {конкурент: 'YYYY-MM-01' первого упоминания в теме} —
    строится first_seen_months() из полной истории (месяц, конкурент).
    """
    as_of = date.fromisoformat(as_of_month)
    window_start = _shift_months(as_of, -(window_months - 1))
    total = [c for c, first in first_seen.items() if date.fromisoformat(first) <= as_of]
    if not total:
        return 0.0
    new = [c for c in total if window_start <= date.fromisoformat(first_seen[c]) <= as_of]
    return len(new) / len(total)

_EXCLUSION_FILTER = (
    "sig.is_duplicate_of IS NULL AND coalesce(sig.excluded_from_timeseries, false) = false"
)

_THEME_MONTHLY = f"""
MATCH (sig:Signal)-[:BELONGS_TO_THEME]->(:MarketTheme {{slug: $slug}})
WHERE {_EXCLUSION_FILTER}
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

_TOTAL_MONTHLY = f"""
MATCH (sig:Signal)
WHERE {_EXCLUSION_FILTER}
OPTIONAL MATCH (sig)-[:CAME_FROM]->(src:Source)
RETURN toString(date.truncate('month', sig.date)) AS month,
       coalesce(src.source_type, 'unknown') AS source_type,
       count(DISTINCT sig) AS total_count
"""

# A6: (месяц, конкурент) по всей истории темы — для доли новых игроков.
# Отдельно от _THEME_MONTHLY: там players собираются per-source_type, здесь
# нужен per-month список игроков без разбивки, чтобы найти первое появление.
_THEME_PLAYERS_BY_MONTH = f"""
MATCH (sig:Signal)-[:BELONGS_TO_THEME]->(:MarketTheme {{slug: $slug}})
WHERE {_EXCLUSION_FILTER}
MATCH (sig)-[:MENTIONS]->(c:Competitor)
RETURN toString(date.truncate('month', sig.date)) AS month,
       c.canonical_name AS competitor
"""

_UPSERT = text(
    """
    INSERT INTO time_series_points
      (theme_slug, month, source_type, mention_count, mention_share,
       sentiment_avg, unique_players, new_players_rate)
    VALUES
      (:theme_slug, :month, :source_type, :mention_count, :mention_share,
       :sentiment_avg, :unique_players, :new_players_rate)
    ON CONFLICT (theme_slug, month, source_type) DO UPDATE SET
      mention_count = EXCLUDED.mention_count,
      mention_share = EXCLUDED.mention_share,
      sentiment_avg = EXCLUDED.sentiment_avg,
      unique_players = EXCLUDED.unique_players,
      new_players_rate = EXCLUDED.new_players_rate
    """
)


async def refresh_time_series(theme_slug: str) -> int:
    """Пересчитывает точки темы из графа. Возвращает число точек."""
    theme_rows = await neo4j_client.execute_read(_THEME_MONTHLY, slug=theme_slug)
    total_rows = await neo4j_client.execute_read(_TOTAL_MONTHLY)
    totals = {(r["month"], r["source_type"]): r["total_count"] for r in total_rows}

    # A6: доля новых игроков — по всей истории темы, без разбивки по
    # source_type (это свойство темы целиком, не отдельного источника).
    player_rows = await neo4j_client.execute_read(_THEME_PLAYERS_BY_MONTH, slug=theme_slug)
    first_seen = first_seen_months(
        [(r["month"], r["competitor"]) for r in player_rows if r["competitor"]]
    )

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
                "new_players_rate": (
                    compute_new_players_rate(first_seen, row["month"])
                    if first_seen
                    else None
                ),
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
           sentiment_avg, unique_players, new_players_rate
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
    unique_players, source_coverage, new_players_rate (A6, справочно — не
    входит в формулу TrendStrength). Пропущенные месяцы заполняются нулями —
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
            new_players_rate=("new_players_rate", "max"),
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
