"""Change Point Detection — вторая независимая оценка тренда (T3.13).

Манн-Кендалл и Duration карают немонотонные ряды. Но стратегически
важный сценарий — переход рынка в новое состояние: тема резко выросла
и вышла на плато. Через несколько месяцев после плато Манн-Кендалл
скажет «тренда нет», хотя рынок уже необратимо изменился.

compute_structural_break ловит именно это: величину структурного сдвига
уровня. Финальная сила тренда — максимум из монотонного и структурного
сигнала (combined_trend_signal), т.е. срабатывает любой из сценариев.

Свою реализацию не пишем — ruptures.Pelt (правило CLAUDE.md), тот же
кусочно-линейный подход и BIC-штраф, что и в trend_tests.
"""

import numpy as np
import ruptures as rpt
import structlog
from pydantic import BaseModel

from app.layer4_analytics.decomposition import decompose_series
from app.layer4_analytics.trend_tests import PELT_PENALTY_FACTOR

log = structlog.get_logger()

# Минимальный сегмент до/после слома; нужно ≥ 2·min_size точек.
MIN_SEGMENT = 6
# Сдвиг в 2 сигмы уровня считаем максимально выраженным (score = 1.0).
FULL_SHIFT_SIGMAS = 2.0


class StructuralBreak(BaseModel):
    score: float  # 0-1: насколько выражен сдвиг уровня
    break_index: int | None  # индекс последнего слома в серии (или None)


def compute_structural_break(
    values: list[float], min_size: int = MIN_SEGMENT
) -> StructuralBreak:
    """Оценка величины последнего структурного сдвига уровня тренда.

    Ряд раскладывается STL (как в analyze_trend), Pelt по кусочно-линейной
    модели ищет сломы; для последнего слома считается величина сдвига
    средних уровней до/после, нормированная на разброс серии.
    """
    y = np.asarray(decompose_series(values).trend, dtype=float)
    n = len(y)
    if n < 2 * min_size:
        return StructuralBreak(score=0.0, break_index=None)

    diffs = np.diff(y)
    sigma2 = max(
        float((np.median(np.abs(diffs - np.median(diffs))) / 0.6745) ** 2 / 2), 1e-6
    )
    penalty = PELT_PENALTY_FACTOR * float(np.log(n)) * sigma2
    signal = np.column_stack([y, np.arange(n, dtype=float), np.ones(n)])
    try:
        breakpoints = (
            rpt.Pelt(model="linear", min_size=min_size, jump=1)
            .fit(signal)
            .predict(pen=penalty)
        )
    except Exception as exc:  # noqa: BLE001 — вырожденная серия
        log.warning("change_point_pelt_failed", error=str(exc))
        return StructuralBreak(score=0.0, break_index=None)

    internal = [int(b) for b in breakpoints if b < n]
    if not internal:
        return StructuralBreak(score=0.0, break_index=None)

    last_break = internal[-1]
    mean_before = float(y[:last_break].mean())
    mean_after = float(y[last_break:].mean())
    std_all = float(y.std())
    if std_all == 0:
        return StructuralBreak(score=0.0, break_index=last_break)

    shift_sigmas = abs(mean_after - mean_before) / std_all
    score = min(shift_sigmas / FULL_SHIFT_SIGMAS, 1.0)
    return StructuralBreak(score=round(score, 4), break_index=last_break)


def combined_trend_signal(monotonic_signal: float, structural_score: float) -> float:
    """Сила тренда как максимум монотонного и структурного сигнала.

    Монотонный рост — работает первое; резкий сдвиг + плато — второе.
    Оба сценария ловятся (T3.13).
    """
    return max(monotonic_signal, structural_score)
