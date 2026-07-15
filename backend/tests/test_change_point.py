"""Тесты Change Point Detection (T3.13)."""

import random

from app.layer4_analytics.change_point import (
    combined_trend_signal,
    compute_structural_break,
)


def test_level_shift_detected() -> None:
    # 12 месяцев на уровне 20, затем 12 на уровне 60 — резкий сдвиг + плато
    rng = random.Random(3)
    values = [20.0 + rng.uniform(-1, 1) for _ in range(12)]
    values += [60.0 + rng.uniform(-1, 1) for _ in range(12)]
    result = compute_structural_break(values)
    assert result.score > 0.5
    assert result.break_index is not None
    assert 9 <= result.break_index <= 15  # слом около месяца 12


def test_monotonic_ramp_has_no_structural_break() -> None:
    # гладкий монотонный рост — структурного сдвига уровня нет
    values = [10.0 + 0.5 * i for i in range(24)]
    result = compute_structural_break(values)
    assert result.score == 0.0
    assert result.break_index is None


def test_flat_noise_has_no_structural_break() -> None:
    rng = random.Random(11)
    values = [30.0 + rng.uniform(-2, 2) for _ in range(24)]
    result = compute_structural_break(values)
    assert result.score < 0.3


def test_short_series_returns_zero() -> None:
    assert compute_structural_break([1.0, 2.0, 3.0]).score == 0.0


def test_combined_signal_catches_both_scenarios() -> None:
    # монотонный рост: силён монотонный сигнал, структурного нет
    assert combined_trend_signal(monotonic_signal=0.8, structural_score=0.0) == 0.8
    # резкий сдвиг + плато: монотонный слаб, структурный силён
    assert combined_trend_signal(monotonic_signal=0.15, structural_score=0.9) == 0.9
