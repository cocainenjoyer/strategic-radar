"""Статистические тренд-тесты (T3.5). Формулы — docs/SCORING.md.

Манн-Кендалл и наклон Сена — pymannkendall, точки слома — ruptures (Pelt).
Свои реализации не пишем (правило CLAUDE.md).
"""

import numpy as np
import pymannkendall as mk
import ruptures as rpt
import structlog
from pydantic import BaseModel

from app.layer4_analytics.decomposition import decompose_series

log = structlog.get_logger()

MIN_POINTS = 8  # меньше — тесты не имеют смысла
SIGNIFICANCE_P = 0.05
# Множитель BIC-штрафа Pelt; сам штраф масштабируется оценкой шума серии
PELT_PENALTY_FACTOR = 10


class TrendAnalysis(BaseModel):
    trend: str  # increasing | decreasing | no trend | insufficient data
    p_value: float | None
    slope: float | None  # наклон Сена, единиц в месяц
    months_since_break: int | None
    total_months: int
    is_significant: bool
    stl_applied: bool = False  # тесты шли по STL-тренду, а не по сырому ряду


def analyze_trend(values: list[float]) -> TrendAnalysis:
    """Тренд-тесты одной серии (значения по месяцам, без пропусков).

    Перед тестами ряд раскладывается через STL и Манн-Кендалл / наклон Сена /
    Pelt применяются к компоненте trend — так сезонность не маскирует тренд
    (T3.12). На коротких рядах STL пропускается (см. decompose_series).
    """
    total = len(values)
    if total < MIN_POINTS:
        return TrendAnalysis(
            trend="insufficient data",
            p_value=None,
            slope=None,
            months_since_break=None,
            total_months=total,
            is_significant=False,
        )

    decomposition = decompose_series(values)
    trend_values = decomposition.trend

    result = mk.original_test(trend_values)
    months_since_break = _months_since_last_break(trend_values)
    return TrendAnalysis(
        trend=result.trend,
        p_value=round(float(result.p), 6),
        slope=round(float(result.slope), 6),
        months_since_break=months_since_break,
        total_months=total,
        is_significant=bool(result.p < SIGNIFICANCE_P and result.trend != "no trend"),
        stl_applied=decomposition.applied,
    )


def _months_since_last_break(values: list[float]) -> int:
    """Месяцев от последнего слома (Pelt) до конца серии.

    Кусочно-линейная модель (CostLinear): слом — это смена уровня или
    темпа. Устойчивый монотонный рост ложится на одну прямую и сломов
    не имеет; Pelt по сырым значениям (rbf/l2) резал бы и гладкий
    рост — устойчивый тренд терял бы Duration.

    Штраф масштабируется робастной оценкой шума (MAD первых разностей),
    иначе CostLinear (сумма квадратов остатков) режет ряды с крупными
    значениями даже без сломов — штраф BIC-вида: factor · log(n) · σ².
    """
    y = np.asarray(values, dtype=float)
    n = len(y)
    diffs = np.diff(y)
    sigma2 = max(
        float((np.median(np.abs(diffs - np.median(diffs))) / 0.6745) ** 2 / 2), 1e-6
    )
    penalty = PELT_PENALTY_FACTOR * float(np.log(n)) * sigma2
    signal = np.column_stack([y, np.arange(n, dtype=float), np.ones(n)])
    try:
        breakpoints = (
            rpt.Pelt(model="linear", min_size=3, jump=1).fit(signal).predict(pen=penalty)
        )
    except Exception as exc:  # noqa: BLE001 — вырожденная серия (константа и т.п.)
        log.warning("pelt_failed", error=str(exc))
        return n
    # ruptures всегда возвращает len(signal) последней точкой
    internal_breaks = [int(b) for b in breakpoints if b < n]
    if not internal_breaks:
        return n
    return n - internal_breaks[-1]


def compute_persistence_seasonal(values: list[float], period: int = 12) -> float | None:
    """Альтернативный путь (A4, опционально): сезонный вариант Манна-Кендалла
    (pymannkendall.seasonal_test) вместо STL+обычный тест. Не включена в
    основной пайплайн — только для сравнения при калибровке порогов, какой
    подход даёт более устойчивую оценку persistence на реальных сезонных темах.
    Возвращает None, если данных недостаточно для хотя бы 2 полных периодов.
    """
    if len(values) < 2 * period:
        return None
    result = mk.seasonal_test(values, period=period)
    if result.trend == "no trend":
        return 0.0
    return round(1.0 - float(result.p), 6)
