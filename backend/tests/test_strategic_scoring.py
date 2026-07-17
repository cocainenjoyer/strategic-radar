"""Юнит-тесты чистых функций стратегического скоринга (docs/SCORING.md)."""

import inspect
import math
import random

from app.layer4_analytics.strategic_scorer import (
    SourceTrend,
    classify_addressing,
    compute_business_impact,
    compute_duration,
    compute_monotonic_signal,
    compute_persistence,
    compute_source_agreement,
    compute_strategic_relevance,
    compute_trend_strength,
)
from app.layer4_analytics.trend_tests import analyze_trend


def test_persistence_from_significant_trend() -> None:
    values = [10 + 1.5 * i for i in range(20)]
    analysis = analyze_trend(values)
    assert compute_persistence(analysis) > 0.95


def test_persistence_zero_for_no_trend() -> None:
    rng = random.Random(3)
    analysis = analyze_trend([10 + rng.uniform(-1, 1) for _ in range(20)])
    if analysis.trend == "no trend":
        assert compute_persistence(analysis) == 0.0


def test_duration_proportion() -> None:
    assert compute_duration(20, 20) == 1.0
    assert compute_duration(6, 24) == 0.25
    assert compute_duration(None, 24) == 0.0
    assert compute_duration(30, 24) == 1.0  # cap


def test_source_agreement_dominant_direction() -> None:
    trends = [
        SourceTrend(source_type="official_press", trend="increasing", p_value=0.001),
        SourceTrend(source_type="industry_media", trend="increasing", p_value=0.02),
        SourceTrend(source_type="financial_results", trend="increasing", p_value=0.005),
        SourceTrend(source_type="regulator_press", trend="no trend", p_value=0.4),
    ]
    # 3 значимых в одном направлении из 4 типов
    assert compute_source_agreement(trends) == 0.75


def test_source_agreement_zero_without_significant() -> None:
    trends = [
        SourceTrend(source_type="a", trend="no trend", p_value=0.5),
        SourceTrend(source_type="b", trend="increasing", p_value=0.2),  # не значим
    ]
    assert compute_source_agreement(trends) == 0.0


def test_strategic_relevance_floor_and_cap() -> None:
    assert compute_strategic_relevance(0, 12) == 0.0
    assert compute_strategic_relevance(1, 12) == 0.3  # нижний порог
    assert compute_strategic_relevance(6, 12) == 0.5
    assert compute_strategic_relevance(15, 12) == 1.0  # cap


def test_monotonic_signal_weights() -> None:
    assert math.isclose(compute_monotonic_signal(1.0, 1.0), 1.0)
    assert math.isclose(compute_monotonic_signal(1.0, 0.0), 0.6)


def test_trend_strength_from_monotonic() -> None:
    # монотонный: persistence/duration высокие, structural=0, полное согласие
    ts = compute_trend_strength(1.0, 1.0, 0.0, 1.0)
    assert math.isclose(ts, 1.0)  # 0.5·max(1.0,0)+0.5·1.0


def test_trend_strength_from_structural_break() -> None:
    # монотонный сигнал слаб, но структурный сдвиг силён — сила тренда высока
    ts = compute_trend_strength(0.1, 0.1, 1.0, 0.6)
    # monotonic=0.1, combined=max(0.1,1.0)=1.0, ts=0.5·1.0+0.5·0.6=0.8
    assert math.isclose(ts, 0.8)


def test_business_impact_is_relevance() -> None:
    assert compute_business_impact(0.42) == 0.42


def test_trend_strength_and_business_impact_are_independent_branches() -> None:
    """A5: TrendStrength (тайм-серия) и BusinessImpact (обход графа целей)
    должны считаться параллельными функциями, не одна из другой — ни одна
    не принимает выход другой как аргумент. Проверяем на уровне сигнатур:
    рефакторинг, который бы связал ветки (например, добавил business_impact
    параметром в compute_trend_strength), сломает этот тест явно."""
    trend_strength_params = set(inspect.signature(compute_trend_strength).parameters)
    business_impact_params = set(inspect.signature(compute_business_impact).parameters)

    assert "business_impact" not in trend_strength_params
    assert "strategic_relevance" not in trend_strength_params
    assert "persistence" not in business_impact_params
    assert "duration" not in business_impact_params
    assert "source_agreement" not in business_impact_params
    assert "structural_break_score" not in business_impact_params


def test_classify_addressing_buckets() -> None:
    # оба высоки → досье
    assert classify_addressing(0.8, 0.6, 0.6, 0.3) == "briefing"
    # тренд силён, но банку не важно → отраслевой контекст
    assert classify_addressing(0.8, 0.1, 0.6, 0.3) == "industry_context"
    # важно, но тренда нет → на расследование
    assert classify_addressing(0.2, 0.6, 0.6, 0.3) == "investigate"
    # ни то ни другое
    assert classify_addressing(0.2, 0.1, 0.6, 0.3) == "none"


def test_long_steady_trend_becomes_briefing() -> None:
    """Сценарий SCORING.md: монотонный рост 20 месяцев + связь с целью → досье."""
    values = [10 + 1.5 * i + random.Random(42).uniform(-0.5, 0.5) for i in range(20)]
    analysis = analyze_trend(values)
    persistence = compute_persistence(analysis)
    duration = compute_duration(analysis.months_since_break, analysis.total_months)
    agreement = compute_source_agreement(
        [
            SourceTrend(source_type="official_press", trend="increasing", p_value=0.001),
            SourceTrend(source_type="industry_media", trend="increasing", p_value=0.01),
        ]
    )
    trend_strength = compute_trend_strength(persistence, duration, 0.0, agreement)
    business_impact = compute_business_impact(compute_strategic_relevance(2, 12))
    assert trend_strength >= 0.6
    assert classify_addressing(trend_strength, business_impact, 0.6, 0.3) == "briefing"


def test_noise_does_not_become_briefing() -> None:
    rng = random.Random(7)
    values = [10 + rng.uniform(-2, 2) for _ in range(20)]
    values[12] = 40
    analysis = analyze_trend(values)
    persistence = compute_persistence(analysis)
    duration = compute_duration(analysis.months_since_break, analysis.total_months)
    trend_strength = compute_trend_strength(persistence, duration, 0.0, 0.0)
    business_impact = compute_business_impact(0.3)
    assert classify_addressing(trend_strength, business_impact, 0.6, 0.3) != "briefing"