"""Стратегический скоринг тренда (T3.6 + T3.14). Формула — docs/SCORING.md,
разделение — STRATEGIC_V2.md §4.

Две независимые оси вместо единого TrendScore:
- TrendStrength = 0.5·max(monotonic, structural) + 0.5·SourceAgreement
  (насколько тренд реален в мире), где monotonic = 0.6·Persistence + 0.4·Duration,
  structural = ChangePoint score;
- BusinessImpact = StrategicRelevance (насколько тренд важен банку).
Досье формируется, только если ОБЕ выше своих порогов. trend_score
(произведение осей) остаётся как приоритет сортировки и обратная совместимость.

Скоринг перевёрнут относительно тактического: награждаются старые,
медленные, устойчивые движения. Чистые функции отделены от оркестратора.
"""

from collections import Counter
from datetime import date

import structlog
from pydantic import BaseModel

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer4_analytics.change_point import (
    combined_trend_signal,
    compute_structural_break,
)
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
    # Две оси T3.14
    trend_strength: float
    business_impact: float
    # Приоритет/легаси: произведение осей
    trend_score: float
    addressing: str  # briefing | industry_context | investigate | none
    # Разбор факторов
    persistence: float
    duration: float
    source_agreement: float
    strategic_relevance: float
    monotonic_signal: float
    structural_break_score: float
    structural_break_index: int | None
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


def compute_monotonic_signal(persistence: float, duration: float) -> float:
    """Сигнал монотонного тренда (STRATEGIC_V2.md §4)."""
    return 0.6 * persistence + 0.4 * duration


def compute_trend_strength(
    persistence: float,
    duration: float,
    structural_break_score: float,
    source_agreement: float,
) -> float:
    """Объективная сила тренда: есть ли он в данных вообще.

    Максимум из монотонного и структурного сигнала (любой сценарий ловится),
    усреднённый с согласованностью независимых источников.
    """
    monotonic = compute_monotonic_signal(persistence, duration)
    combined = combined_trend_signal(monotonic, structural_break_score)
    return float(0.5 * combined + 0.5 * source_agreement)


def compute_business_impact(strategic_relevance: float) -> float:
    """Значимость тренда для банка — обход графа целей (уже посчитан)."""
    return strategic_relevance


def classify_addressing(
    trend_strength: float,
    business_impact: float,
    min_trend_strength: float,
    min_business_impact: float,
) -> str:
    """Корзина адресации по двум осям (STRATEGIC_V2.md §4).

    briefing — оба высоки: досье стратегу.
    industry_context — тренд сильный, но нас не касается: отраслевой контекст.
    investigate — важно, но данных/сигнала нет: подсветить для расследования.
    none — ни то ни другое.
    """
    strong = trend_strength >= min_trend_strength
    important = business_impact >= min_business_impact
    if strong and important:
        return "briefing"
    if strong:
        return "industry_context"
    if important:
        return "investigate"
    return "none"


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

    structural = compute_structural_break(values)
    monotonic = compute_monotonic_signal(persistence, duration)
    trend_strength = compute_trend_strength(
        persistence, duration, structural.score, source_agreement
    )
    business_impact = compute_business_impact(strategic_relevance)
    trend_score = trend_strength * business_impact

    thresholds = scoring_config()["strategic_thresholds"]
    min_ts = float(thresholds["min_trend_strength"])
    min_bi = float(thresholds["min_business_impact"])
    addressing = classify_addressing(trend_strength, business_impact, min_ts, min_bi)

    score = StrategicScore(
        theme_slug=theme_slug,
        trend_strength=round(trend_strength, 4),
        business_impact=round(business_impact, 4),
        trend_score=round(trend_score, 4),
        addressing=addressing,
        persistence=round(persistence, 4),
        duration=round(duration, 4),
        source_agreement=round(source_agreement, 4),
        strategic_relevance=round(strategic_relevance, 4),
        monotonic_signal=round(monotonic, 4),
        structural_break_score=structural.score,
        structural_break_index=structural.break_index,
        passed_threshold=addressing == "briefing",
        analysis=analysis,
        source_trends=source_trends,
        related_b_goals=[dict(r) for r in related],
    )
    log.info(
        "theme_scored",
        theme=theme_slug,
        trend_strength=score.trend_strength,
        business_impact=score.business_impact,
        addressing=addressing,
    )
    return score
