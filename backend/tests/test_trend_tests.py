"""Тренд-тесты на синтетических рядах (docs/SCORING.md «Тестируемость»)."""

import random

from app.layer4_analytics.trend_tests import analyze_trend


def test_monotonic_growth_is_significant() -> None:
    values = [10 + 1.5 * i + random.Random(42).uniform(-0.5, 0.5) for i in range(20)]
    result = analyze_trend(values)
    assert result.trend == "increasing"
    assert result.is_significant
    assert result.p_value is not None and result.p_value < 0.01
    assert result.slope is not None and result.slope > 1.0


def test_noise_with_spike_is_not_significant() -> None:
    rng = random.Random(7)
    values = [10 + rng.uniform(-2, 2) for _ in range(20)]
    values[12] = 40  # одиночный выброс
    result = analyze_trend(values)
    assert not result.is_significant


def test_decreasing_trend_detected() -> None:
    values = [100 - 2.0 * i for i in range(15)]
    result = analyze_trend(values)
    assert result.trend == "decreasing"
    assert result.is_significant


def test_short_series_insufficient() -> None:
    result = analyze_trend([1, 2, 3])
    assert result.trend == "insufficient data"
    assert not result.is_significant


def test_break_detected_after_level_shift() -> None:
    # 12 месяцев на уровне 10, затем 12 на уровне 50 — слом посередине
    values = [10.0] * 12 + [50.0] * 12
    noise = random.Random(1)
    values = [v + noise.uniform(-1, 1) for v in values]
    result = analyze_trend(values)
    assert result.months_since_break is not None
    # Pelt локализует слом с точностью ±2 месяца; важно, что он найден
    # (иначе было бы 24 — вся длина серии)
    assert result.months_since_break <= 15

    # монотонный ряд без сломов — вся длина серии
    steady = [10 + i * 0.1 for i in range(24)]
    steady_result = analyze_trend(steady)
    assert steady_result.months_since_break == 24
