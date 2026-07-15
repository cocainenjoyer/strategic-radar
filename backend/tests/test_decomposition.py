"""Тесты STL-декомпозиции (T3.12)."""

import math

from app.layer4_analytics.decomposition import decompose_series
from app.layer4_analytics.trend_tests import analyze_trend


def _seasonal_series(n: int, slope: float = 0.5, amplitude: float = 8.0) -> list[float]:
    # линейный тренд + сильная годовая сезонность (period=12)
    return [
        10.0 + slope * i + amplitude * math.sin(2 * math.pi * (i % 12) / 12)
        for i in range(n)
    ]


def test_stl_skipped_on_short_series() -> None:
    values = _seasonal_series(18)
    decomp = decompose_series(values)
    assert decomp.applied is False
    assert decomp.seasonal is None
    assert decomp.trend == values  # сырой ряд как тренд


def test_stl_extracts_monotonic_trend_from_seasonal_series() -> None:
    values = _seasonal_series(36, slope=0.5, amplitude=8.0)
    decomp = decompose_series(values)
    assert decomp.applied is True
    assert decomp.seasonal is not None and decomp.residual is not None
    # сезонность снята — trend-компонента почти монотонно растёт
    trend = decomp.trend
    rising = sum(1 for a, b in zip(trend, trend[1:], strict=False) if b >= a)
    assert rising >= int(0.9 * (len(trend) - 1))
    # амплитуда сезонной компоненты заметна (декомпозиция реально сработала)
    assert max(decomp.seasonal) - min(decomp.seasonal) > 5.0


def test_analyze_trend_reports_stl_applied() -> None:
    long_series = _seasonal_series(36, slope=0.6, amplitude=6.0)
    result = analyze_trend(long_series)
    assert result.stl_applied is True
    assert result.trend == "increasing"  # тренд виден несмотря на сезонность

    short_series = [10 + i for i in range(12)]
    assert analyze_trend(short_series).stl_applied is False
