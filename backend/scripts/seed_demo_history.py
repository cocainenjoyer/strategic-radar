"""Синтетическая демо-история для стратегического контура.

Пока нет реального бэкфилла (T3.3 требует GigaChat), создаёт изолированную
тему `[DEMO]` с правдоподобной 24-месячной историей: медленный устойчивый
рост по трём типам источников. На ней можно показать весь стратегический
цикл: тренд-тесты → скоринг → досье → страница → ретро-валидация.

Реальные темы не затрагиваются; удаление: --wipe.

Запуск из backend/: python -m scripts.seed_demo_history [--wipe]
"""

import argparse
import asyncio
import random
from datetime import date

import structlog
from sqlalchemy import text

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client
from app.layer4_analytics.strategic_scorer import score_theme
from app.layer4_analytics.time_series import build_series
from app.layer5_recommend.briefing import series_snapshot, template_narrative
from app.layer5_recommend.briefing_repository import save_briefing

log = structlog.get_logger()

DEMO_SLUG = "demo_deposit_rates"
DEMO_NAME = "[DEMO] Конкуренция по ставкам вкладов"
SOURCE_TYPES = ["official_press", "industry_media", "regulator_press"]
MONTHS = 24

_UPSERT = text(
    """
    INSERT INTO time_series_points
      (theme_slug, month, source_type, mention_count, mention_share,
       sentiment_avg, unique_players)
    VALUES (:theme_slug, :month, :source_type, :mention_count, :mention_share,
            :sentiment_avg, :unique_players)
    ON CONFLICT (theme_slug, month, source_type) DO UPDATE SET
      mention_count = EXCLUDED.mention_count
    """
)


def _month(offset_back: int) -> date:
    today = date.today().replace(day=1)
    year = today.year + (today.month - 1 - offset_back) // 12
    month = (today.month - 1 - offset_back) % 12 + 1
    return date(year, month, 1)


async def seed() -> None:
    # Идемпотентность: убираем прежние досье по демо-теме, чтобы повторный
    # запуск (make demo-data) не плодил дубли карточек в UI. Тайм-серия
    # обновляется через UPSERT ниже, узел темы — через MERGE.
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM strategic_briefings WHERE theme_slug = :slug"),
            {"slug": DEMO_SLUG},
        )
    await neo4j_client.execute_write(
        "MERGE (t:MarketTheme {slug: $slug}) SET t.name = $name, "
        "t.description = 'Синтетическая тема для демо стратегического контура'",
        slug=DEMO_SLUG,
        name=DEMO_NAME,
    )
    # Связываем демо-тему с одной реальной целью уровня B, иначе BusinessImpact=0
    # и досье не пройдёт шлюз значимости (T3.14). Берём любую цель уровня B.
    await neo4j_client.execute_write(
        """
        MATCH (g:Goal {level: 'B'}) WITH g LIMIT 1
        MATCH (t:MarketTheme {slug: $slug})
        MERGE (t)-[:RELATES_TO]->(g)
        """,
        slug=DEMO_SLUG,
    )
    linked = await neo4j_client.execute_read(
        "MATCH (:MarketTheme {slug: $slug})-[:RELATES_TO]->(g:Goal {level: 'B'}) "
        "RETURN count(g) AS n",
        slug=DEMO_SLUG,
    )
    if not linked or linked[0]["n"] == 0:
        log.warning("demo_no_b_goal_to_link", hint="сначала импортируй граф целей")
    rng = random.Random(2026)
    async with postgres_client.engine.begin() as conn:
        for back in range(MONTHS - 1, -1, -1):
            growth = (MONTHS - 1 - back) * 0.9  # медленный устойчивый рост
            for i, source_type in enumerate(SOURCE_TYPES):
                base = 4 + 2 * i
                count = max(1, round(base + growth + rng.uniform(-0.7, 0.7)))
                await conn.execute(
                    _UPSERT,
                    {
                        "theme_slug": DEMO_SLUG,
                        "month": _month(back),
                        "source_type": source_type,
                        "mention_count": count,
                        "mention_share": None,
                        "sentiment_avg": -0.4 + rng.uniform(-0.1, 0.1),
                        "unique_players": rng.randint(2, 6),
                    },
                )
    log.info("demo_history_seeded", theme=DEMO_SLUG, months=MONTHS)

    score = await score_theme(DEMO_SLUG, MONTHS)
    if not score.passed_threshold:
        log.warning("demo_theme_below_threshold", trend_score=score.trend_score)
        return
    series = await build_series(DEMO_SLUG, MONTHS)
    briefing_id = await save_briefing(
        theme_slug=DEMO_SLUG,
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
        narrative=template_narrative(score, DEMO_NAME, series),
        snapshot=series_snapshot(score, series),
    )
    log.info("demo_briefing_created", id=briefing_id, trend_score=score.trend_score)


async def wipe() -> None:
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM time_series_points WHERE theme_slug = :slug"),
            {"slug": DEMO_SLUG},
        )
        await conn.execute(
            text("DELETE FROM strategic_briefings WHERE theme_slug = :slug"),
            {"slug": DEMO_SLUG},
        )
    await neo4j_client.execute_write(
        "MATCH (t:MarketTheme {slug: $slug}) DETACH DELETE t", slug=DEMO_SLUG
    )
    log.info("demo_history_wiped", theme=DEMO_SLUG)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Демо-история стратегического контура")
    parser.add_argument("--wipe", action="store_true")
    args = parser.parse_args()
    await wipe() if args.wipe else await seed()
    await neo4j_client.close()
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
