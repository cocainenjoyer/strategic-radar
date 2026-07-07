"""Стратегическое досье (T3.8 в шаблонном варианте).

Нарратив собирается детерминированным шаблоном из результатов
тренд-анализа — LLM-вариант (prompts/briefing.md) подключится после
получения креденшелов GigaChat, интерфейс не изменится.
TODO: T3.8 — заменить template_narrative на LLM с фолбэком на шаблон.
"""

from typing import Any

import pandas as pd

from app.layer4_analytics.strategic_scorer import StrategicScore

DIRECTION_LABEL = {"increasing": "рост", "decreasing": "спад"}


def template_narrative(
    score: StrategicScore, theme_name: str, series: pd.DataFrame
) -> dict[str, Any]:
    """Нарратив досье по схеме docs/PROMPTS.md (промпт 3), без LLM."""
    analysis = score.analysis
    direction = DIRECTION_LABEL.get(analysis.trend, analysis.trend)
    months = analysis.months_since_break or analysis.total_months
    slope = analysis.slope or 0.0

    first = float(series["mention_count"].iloc[0]) if not series.empty else 0.0
    last = float(series["mention_count"].iloc[-1]) if not series.empty else 0.0
    agree_types = sum(
        1
        for s in score.source_trends
        if s.p_value is not None and s.p_value < 0.05 and s.trend != "no trend"
    )

    headline = (
        f"{theme_name}: устойчивый {direction} {months} мес. "
        f"(TrendScore {score.trend_score:.2f})"
    )
    essence = (
        f"По теме «{theme_name}» обнаружен статистически значимый {direction} "
        f"интенсивности сигналов: p-value Манна-Кендалла {analysis.p_value}, "
        f"наклон Сена {slope:+.2f} упоминаний/мес. Движение продолжается "
        f"{months} мес. без слома тренда; согласованность независимых типов "
        f"источников — {agree_types} из {len(score.source_trends)}."
    )
    retrospective = (
        f"За окно наблюдения интенсивность изменилась с {first:.0f} до {last:.0f} "
        f"упоминаний в месяц. Устойчивость и длительность движения отличают его "
        f"от новостных всплесков: это медленный сдвиг, а не разовое событие."
    )
    forecast = (
        f"При сохранении текущей скорости ({slope:+.2f}/мес.) за 12 месяцев "
        f"интенсивность достигнет ~{last + 12 * slope:.0f} упоминаний/мес. "
        f"Прогноз опирается только на наблюдаемые темп и длительность."
    )
    if analysis.trend == "increasing":
        options = [
            {
                "label": "Переоценить приоритеты портфеля",
                "description": (
                    "Сверить инвестиции и цели уровня B с растущей темой — "
                    "усиление тренда меняет вес связанных направлений."
                ),
            },
            {
                "label": "Запросить углублённый анализ",
                "description": (
                    "Поручить профильному блоку разбор драйверов тренда "
                    "и позиций конкурентов по теме."
                ),
            },
        ]
        risks = (
            "Игнорирование устойчивого роста темы ведёт к запаздывающей реакции: "
            "конкуренты, начавшие раньше, получат структурное преимущество."
        )
    else:
        options = [
            {
                "label": "Пересмотреть экспозицию на угасающую тему",
                "description": (
                    "Проверить, не заложены ли в цели и бюджеты ожидания, "
                    "противоречащие спаду темы."
                ),
            },
            {
                "label": "Зафиксировать высвобождающиеся ресурсы",
                "description": "Оценить перенос ресурсов с угасающего направления.",
            },
        ]
        risks = (
            "Игнорирование спада ведёт к удержанию ресурсов в направлении "
            "с падающей отдачей."
        )

    return {
        "headline": headline,
        "essence": essence,
        "retrospective": retrospective,
        "forecast": forecast,
        "strategic_options": options,
        "risks_of_ignoring": risks,
    }


def series_snapshot(score: StrategicScore, series: pd.DataFrame) -> dict[str, Any]:
    """Снимок тайм-серии и разбора источников на момент генерации досье."""
    return {
        "labels": [m.strftime("%Y-%m") for m in series["month"]] if not series.empty else [],
        "values": [float(v) for v in series["mention_count"]] if not series.empty else [],
        "unit": "mentions per month",
        "source_trends": [s.model_dump() for s in score.source_trends],
    }
