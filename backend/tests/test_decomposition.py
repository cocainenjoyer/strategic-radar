"""Тесты STL-декомпозиции (T3.12) и условности её применения через ACF (A4)."""

import math

from app.layer4_analytics.decomposition import decompose_series, needs_seasonal_decomposition
from app.layer4_analytics.trend_tests import analyze_trend


def _seasonal_series(n: int, slope: float = 0.5, amplitude: float = 15.0) -> list[float]:
    # линейный тренд + сильная годовая сезонность (period=12).
    # amplitude=15 (не 8) — при слабой амплитуде сырой ACF (тренд+сезонность,
    # без детрендинга) размывается трендом ниже порога значимости 0.4, см. A4.
    return [
        10.0 + slope * i + amplitude * math.sin(2 * math.pi * (i % 12) / 12)
        for i in range(n)
    ]


def _monotonic_series(n: int, slope: float = 0.5) -> list[float]:
    return [10.0 + slope * i for i in range(n)]


def test_needs_seasonal_decomposition_true_for_clear_seasonality() -> None:
    assert needs_seasonal_decomposition(_seasonal_series(36)) is True


def test_needs_seasonal_decomposition_false_for_pure_monotonic() -> None:
    assert needs_seasonal_decomposition(_monotonic_series(36)) is False


def test_needs_seasonal_decomposition_false_on_short_series() -> None:
    assert needs_seasonal_decomposition(_seasonal_series(18)) is False


def test_decompose_series_skips_stl_without_seasonality() -> None:
    values = _monotonic_series(36)
    decomp = decompose_series(values)
    assert decomp.applied is False
    assert decomp.trend == values


def test_stl_skipped_on_short_series() -> None:
    values = _seasonal_series(18)
    decomp = decompose_series(values)
    assert decomp.applied is False
    assert decomp.seasonal is None
    assert decomp.trend == values  # сырой ряд как тренд


def test_stl_extracts_monotonic_trend_from_seasonal_series() -> None:
    values = _seasonal_series(36, slope=0.5, amplitude=15.0)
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
    long_series = _seasonal_series(36, slope=0.6, amplitude=15.0)
    result = analyze_trend(long_series)
    assert result.stl_applied is True
    assert result.trend == "increasing"  # тренд виден несмотря на сезонность

    short_series = [10 + i for i in range(12)]
    assert analyze_trend(short_series).stl_applied is False
