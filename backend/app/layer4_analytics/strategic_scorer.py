"""Стратегический скоринг тренда (T3.6). Формула — docs/SCORING.md.

TrendScore = w1·Persistence + w2·Duration + w3·SourceAgreement
           + w4·StrategicRelevance

Скоринг перевёрнут относительно тактического: награждаются старые,
медленные, устойчивые движения. Чистые функции отделены от оркестратора.
"""

from collections import Counter
from datetime import date

import structlog
from pydantic import BaseModel

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer4_analytics.tactical_scorer import scoring_config
from app.layer4_analytics.time_series import build_series, build_series_by_source
from app.layer4_analytics.trend_tests import (
    SIGNIFICANCE_P,
    TrendAnalysis,
    analyze_trend,
)

log = structlog.get_logger()

# Какая колонка серии считается «значением» темы.
# TODO: продуктовое решение — обсудить с командой (mention_count против
# mention_share; share устойчивее к росту общего потока документов).
SERIES_VALUE_COLUMN = "mention_count"


class SourceTrend(BaseModel):
    source_type: str
    trend: str
    p_value: float | None


class StrategicScore(BaseModel):
    theme_slug: str
    trend_score: float
    persistence: float
    duration: float
    source_agreement: float
    strategic_relevance: float
    passed_threshold: bool
    analysis: TrendAnalysis
    source_trends: list[SourceTrend]
    related_b_goals: list[dict[str, object]]


# ---------- Чистые функции факторов ----------


def compute_persistence(analysis: TrendAnalysis) -> float:
    if analysis.trend in ("no trend", "insufficient data") or analysis.p_value is None:
        return 0.0
    return 1.0 - analysis.p_value


def compute_duration(months_since_break: int | None, total_months: int) -> float:
    if not total_months or months_since_break is None:
        return 0.0
    return min(months_since_break / total_months, 1.0)


def compute_source_agreement(source_trends: list[SourceTrend]) -> float:
    """Доля типов источников, где тест значим и направление совпадает
    с доминирующим."""
    significant = [
        s.trend
        for s in source_trends
        if s.p_value is not None and s.p_value < SIGNIFICANCE_P and s.trend != "no trend"
    ]
    if not significant or not source_trends:
        return 0.0
    _, dominant_count = Counter(significant).most_common(1)[0]
    return dominant_count / len(source_trends)


def compute_strategic_relevance(matched_b_goals: int, total_b_goals: int) -> float:
    if matched_b_goals == 0 or total_b_goals == 0:
        return 0.0
    return max(0.3, min(matched_b_goals / total_b_goals, 1.0))


def compute_trend_score(
    persistence: float, duration: float, source_agreement: float, strategic_relevance: float
) -> float:
    weights = scoring_config()["strategic_weights"]
    return float(
        weights["persistence"] * persistence
        + weights["duration"] * duration
        + weights["source_agreement"] * source_agreement
        + weights["strategic_relevance"] * strategic_relevance
    )


# ---------- Оркестратор ----------

_RELATED_B_GOALS = """
MATCH (:MarketTheme {slug: $slug})-[:RELATES_TO]->(g:Goal {level: 'B'})
OPTIONAL MATCH (m:Manager)-[:OWNS_GOAL]->(g)
RETURN g.goal_id AS goal_id, g.name AS name, m.full_name AS owner_name
"""

_TOTAL_B_GOALS = "MATCH (g:Goal {level: 'B'}) RETURN count(g) AS n"


async def score_theme(
    theme_slug: str, window_months: int = 24, up_to: date | None = None
) -> StrategicScore:
    """up_to — граница «по состоянию на дату» для ретро-валидации (T3.11)."""
    series = await build_series(theme_slug, window_months, up_to)
    values = series[SERIES_VALUE_COLUMN].tolist() if not series.empty else []
    analysis = analyze_trend(values)

    source_trends = []
    for source_type, source_df in (
        await build_series_by_source(theme_slug, window_months, up_to)
    ).items():
        source_analysis = analyze_trend(source_df[SERIES_VALUE_COLUMN].tolist())
        source_trends.append(
            SourceTrend(
                source_type=source_type,
                trend=source_analysis.trend,
                p_value=source_analysis.p_value,
            )
        )

    related = await neo4j_client.execute_read(_RELATED_B_GOALS, slug=theme_slug)
    total_b = (await neo4j_client.execute_read(_TOTAL_B_GOALS))[0]["n"]

    persistence = compute_persistence(analysis)
    duration = compute_duration(analysis.months_since_break, analysis.total_months)
    source_agreement = compute_source_agreement(source_trends)
    strategic_relevance = compute_strategic_relevance(len(related), total_b)
    trend_score = compute_trend_score(
        persistence, duration, source_agreement, strategic_relevance
    )
    threshold = float(scoring_config()["strategic_threshold"])

    score = StrategicScore(
        theme_slug=theme_slug,
        trend_score=round(trend_score, 4),
        persistence=round(persistence, 4),
        duration=round(duration, 4),
        source_agreement=round(source_agreement, 4),
        strategic_relevance=round(strategic_relevance, 4),
        passed_threshold=trend_score >= threshold,
        analysis=analysis,
        source_trends=source_trends,
        related_b_goals=[dict(r) for r in related],
    )
    log.info(
        "theme_scored",
        theme=theme_slug,
        trend_score=score.trend_score,
        passed=score.passed_threshold,
    )
    return score
