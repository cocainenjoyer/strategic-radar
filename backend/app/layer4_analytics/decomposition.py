"""STL-декомпозиция тайм-серии (T3.12, STRATEGIC_V2.md §2; условность — A4).

Сезонные темы (ипотека, налоги, чёрная пятница) имеют цикличные всплески.
Манн-Кендалл на сыром ряду маскирует тренд сезонностью. Раскладываем
observed = trend + seasonal + residual через STL и подаём тренд-тестам
только компоненту trend.

STL применяется УСЛОВНО (A4): безусловное применение искажает и чисто
монотонные ряды без реальной сезонности лишним шумом в trend-компоненте.
needs_seasonal_decomposition() проверяет автокорреляцию на сезонном лаге —
декомпозиция запускается, только если сезонность статистически подтверждена.

Свою реализацию не пишем — statsmodels.tsa.seasonal.STL, statsmodels.tsa.stattools.acf
(правило CLAUDE.md).
"""

import numpy as np
import structlog
from statsmodels.tsa.seasonal import STL
from statsmodels.tsa.stattools import acf

log = structlog.get_logger()

# Годовая сезонность для месячных данных.
DEFAULT_PERIOD = 12
# STL требует строго больше двух полных периодов; на коротких рядах
# декомпозиция ненадёжна — живём с шумом до накопления истории (T3.3).
MIN_POINTS_FOR_STL = 2 * DEFAULT_PERIOD + 1
# Порог |ACF| на сезонном лаге, выше которого сезонность считается значимой.
DEFAULT_ACF_THRESHOLD = 0.4


def needs_seasonal_decomposition(
    values: list[float], period: int = DEFAULT_PERIOD, threshold: float = DEFAULT_ACF_THRESHOLD
) -> bool:
    """Проверяет наличие сезонности через автокорреляцию на лаге period (A4).

    Возвращает False, если данных недостаточно (< 2·period) или сезонность
    не подтверждена. Считается на сыром ряду (с трендом) — тренд размывает
    сигнал автокорреляции, поэтому порог калибруется на реалистично сильной
    сезонности, а не на слабых колебаниях."""
    if len(values) < 2 * period:
        return False
    acf_values = acf(np.asarray(values, dtype=float), nlags=period, fft=True)
    return bool(abs(acf_values[period]) > threshold)


class Decomposition:
    """Результат разложения. seasonal/residual = None, если STL пропущена."""

    def __init__(
        self,
        trend: list[float],
        seasonal: list[float] | None,
        residual: list[float] | None,
        applied: bool,
    ) -> None:
        self.trend = trend
        self.seasonal = seasonal
        self.residual = residual
        self.applied = applied  # была ли реально применена STL


def decompose_series(values: list[float], period: int = DEFAULT_PERIOD) -> Decomposition:
    """Разложить месячный ряд на тренд/сезонность/остаток.

    На рядах короче 2·period+1 точек, а также если needs_seasonal_decomposition()
    не подтвердила сезонность, — STL пропускается, возвращается сырой ряд как
    тренд (fallback, seasonal/residual = None, applied=False).
    """
    y = np.asarray(values, dtype=float)
    n = len(y)
    raw = [float(v) for v in y]
    if n < MIN_POINTS_FOR_STL or n < 2 * period + 1:
        return Decomposition(trend=raw, seasonal=None, residual=None, applied=False)
    if not needs_seasonal_decomposition(values, period):
        log.info("stl_skipped_no_seasonality", points=n, period=period)
        return Decomposition(trend=raw, seasonal=None, residual=None, applied=False)
    try:
        result = STL(y, period=period, robust=True).fit()
    except Exception as exc:  # noqa: BLE001 — вырожденный ряд не должен ронять анализ
        log.warning("stl_failed", error=str(exc), points=n)
        return Decomposition(trend=raw, seasonal=None, residual=None, applied=False)
    log.info("stl_applied", points=n, period=period)
    return Decomposition(
        trend=[float(v) for v in result.trend],
        seasonal=[float(v) for v in result.seasonal],
        residual=[float(v) for v in result.resid],
        applied=True,
    )
