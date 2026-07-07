"""Юнит-тесты чистых функций стратегического скоринга (docs/SCORING.md)."""

import math
import random

from app.layer4_analytics.strategic_scorer import (
    SourceTrend,
    compute_duration,
    compute_persistence,
    compute_source_agreement,
    compute_strategic_relevance,
    compute_trend_score,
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


def test_trend_score_weights() -> None:
    assert math.isclose(compute_trend_score(1.0, 1.0, 1.0, 1.0), 1.0)
    assert math.isclose(compute_trend_score(1.0, 0.0, 0.0, 0.0), 0.35)


def test_long_steady_trend_passes_threshold() -> None:
    """Сценарий SCORING.md: монотонный рост 20 месяцев → TrendScore > 0.7."""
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
    relevance = compute_strategic_relevance(2, 12)
    score = compute_trend_score(persistence, duration, agreement, relevance)
    assert score > 0.7


def test_noise_does_not_pass_threshold() -> None:
    rng = random.Random(7)
    values = [10 + rng.uniform(-2, 2) for _ in range(20)]
    values[12] = 40
    analysis = analyze_trend(values)
    persistence = compute_persistence(analysis)
    duration = compute_duration(analysis.months_since_break, analysis.total_months)
    score = compute_trend_score(persistence, duration, 0.0, 0.3)
    assert score < 0.7