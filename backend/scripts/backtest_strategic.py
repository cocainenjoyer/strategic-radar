"""Ретро-валидация стратегического детектора (T3.11).

Прогоняет тренд-детектор «по состоянию на дату T»: используются только
точки time_series_points с month <= T. Результат — MD-отчёт для демо.

Запуск из backend/:
  python -m scripts.backtest_strategic --up-to 2026-05-01 [--theme slug]

Отчёт: data/generated/backtest_report.md
"""

import argparse
import asyncio
from datetime import date
from pathlib import Path

import structlog

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client
from app.layer4_analytics.strategic_runner import load_themes
from app.layer4_analytics.strategic_scorer import StrategicScore, score_theme
from app.layer4_analytics.tactical_scorer import scoring_config

log = structlog.get_logger()

REPO_ROOT = Path(__file__).parents[2]
DEFAULT_REPORT = REPO_ROOT / "data" / "generated" / "backtest_report.md"


def _score_block(score: StrategicScore) -> str:
    a = score.analysis
    lines = [
        f"- TrendScore: **{score.trend_score:.2f}** "
        f"({'≥' if score.passed_threshold else '<'} порога "
        f"{scoring_config()['strategic_threshold']})",
        f"- Persistence: {score.persistence:.2f} (Манн-Кендалл p={a.p_value}, "
        f"тренд: {a.trend})",
        f"- Duration: {score.duration:.2f} "
        f"({a.months_since_break} мес. без слома из {a.total_months})",
        f"- SourceAgreement: {score.source_agreement:.2f} "
        f"({', '.join(f'{s.source_type}: {s.trend}' for s in score.source_trends) or '—'})",
        f"- StrategicRelevance: {score.strategic_relevance:.2f} "
        f"({len(score.related_b_goals)} связанных целей уровня B)",
        f"- Наклон Сена: {a.slope}",
    ]
    return "\n".join(lines)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Ретро-валидация тренд-детектора")
    parser.add_argument("--up-to", type=date.fromisoformat, required=True)
    parser.add_argument("--theme", help="один slug вместо всех тем")
    parser.add_argument("--window-months", type=int, default=24)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()

    if args.theme:
        themes = [{"slug": args.theme, "name": args.theme}]
    else:
        themes = load_themes()

    detected: list[tuple[dict[str, str], StrategicScore]] = []
    silent: list[tuple[dict[str, str], StrategicScore]] = []
    for theme in themes:
        score = await score_theme(theme["slug"], args.window_months, up_to=args.up_to)
        (detected if score.passed_threshold else silent).append((theme, score))

    lines = [
        "# Ретро-валидация стратегического детектора",
        "",
        f"Дата отсечения: **{args.up_to}** (данные после неё детектору недоступны). "
        f"Окно: {args.window_months} мес. Порог TrendScore: "
        f"{scoring_config()['strategic_threshold']}.",
        "",
        f"## Обнаруженные тренды ({len(detected)})",
        "",
    ]
    if not detected:
        lines.append("_На дату отсечения ни одна тема не прошла порог._")
    for theme, score in detected:
        lines += [
            f"### {theme.get('name', theme['slug'])} (`{theme['slug']}`)",
            "",
            _score_block(score),
            "",
            "**Ретроспективная оценка:** _подтвердить вручную — известен ли этот "
            "тренд задним числом?_",
            "",
        ]
    lines += ["", f"## Темы ниже порога ({len(silent)})", ""]
    for theme, score in silent:
        a = score.analysis
        lines.append(
            f"- `{theme['slug']}`: TrendScore {score.trend_score:.2f} "
            f"(тренд: {a.trend}, точек: {a.total_months})"
        )

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(lines))
    log.info(
        "backtest_report_written",
        report=str(args.report),
        detected=len(detected),
        below_threshold=len(silent),
    )

    await neo4j_client.close()
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
