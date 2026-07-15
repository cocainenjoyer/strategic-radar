"""Периодический стратегический анализ (T3.7).

Прогоняет все темы: пересчёт тайм-серий → тренд-тесты → скоринг.
Темы выше порога — в strategic_briefings (нарратив пока шаблонный,
T3.8). Повторное досье по теме не создаётся, пока не пройдёт cooldown.
"""

from pathlib import Path
from typing import Any

import structlog
import yaml

from app.layer4_analytics.strategic_scorer import score_theme
from app.layer4_analytics.time_series import build_series, refresh_time_series
from app.layer5_recommend.briefing import series_snapshot, template_narrative
from app.layer5_recommend.briefing_repository import has_recent_briefing, save_briefing

log = structlog.get_logger()

THEMES_FILE = Path(__file__).parents[3] / "data" / "seed" / "themes.yaml"
BRIEFING_COOLDOWN_DAYS = 7
WINDOW_MONTHS = 24


def load_themes() -> list[dict[str, Any]]:
    with THEMES_FILE.open() as f:
        themes: list[dict[str, Any]] = yaml.safe_load(f)["themes"]
        return themes


async def run_strategic_analysis(window_months: int = WINDOW_MONTHS) -> dict[str, int]:
    counts = {"themes": 0, "passed": 0, "briefings": 0}
    for theme in load_themes():
        slug = theme["slug"]
        counts["themes"] += 1
        try:
            await refresh_time_series(slug)
            score = await score_theme(slug, window_months)
        except Exception as exc:  # noqa: BLE001 — одна тема не роняет прогон
            log.error("theme_analysis_failed", theme=slug, error=str(exc))
            continue
        if not score.passed_threshold:
            continue
        counts["passed"] += 1
        if await has_recent_briefing(slug, BRIEFING_COOLDOWN_DAYS):
            log.info("briefing_cooldown_skip", theme=slug)
            continue
        series = await build_series(slug, window_months)
        await save_briefing(
            theme_slug=slug,
            score_fields={
                "trend_score": score.trend_score,
                "trend_strength": score.trend_strength,
                "business_impact": score.business_impact,
                "structural_break_score": score.structural_break_score,
                "addressing": score.addressing,
                "persistence": score.persistence,
                "duration": score.duration,
                "source_agreement": score.source_agreement,
                "strategic_relevance": score.strategic_relevance,
                "mann_kendall_p": score.analysis.p_value,
                "sen_slope": score.analysis.slope,
                "duration_months": score.analysis.months_since_break,
            },
            related_b_goals=score.related_b_goals,
            narrative=template_narrative(score, theme["name"], series),
            snapshot=series_snapshot(score, series),
        )
        counts["briefings"] += 1
    log.info("strategic_analysis_done", **counts)
    return counts
