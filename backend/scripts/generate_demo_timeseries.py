"""Демо-тайм-серия стратегического контура (T4, подготовка к демо 2026-07-17).

Полноценных исторических данных (24+ мес.) для настоящего backtesting нет
и за день не появится — честное ограничение MVP. Цель этого скрипта — не
притвориться, что тренд найден на реальных данных, а показать, что
математический пайплайн (условная STL → Манн-Кендалл → Sen's slope →
Change Point → TrendStrength/BusinessImpact) работает целиком, на
прозрачно помеченных демо-точках (is_demo_data=true, миграция 009).

Тема — physical_network_transformation («Трансформация розничной сети»):
реальная тема из themes.yaml, выбрана НЕ как заглушка demo_deposit_rates
(та уже занята более ранним демо стратегического контура), а потому что
у нас пока нет НИ ОДНОГО реального сигнала по ней — 0 риска смешать
синтетику с уже накопленными реальными точками.

# TODO: продуктовое решение — два отклонения от буквального задания, оба
# ради его же цели ("показать, что математика реально что-то делает"):
# 1. Значения "0.03-0.09" из задания похожи на mention_share (долю), но
#    пайплайн тренд-тестов (strategic_scorer.SERIES_VALUE_COLUMN) считает
#    по mention_count — целочисленной колонке. Сохранён смысл (рост ~3х
#    за период + сезонность + шум) в реалистичных единицах mention_count
#    (3 → ~9/мес), а не в долях, которые в INTEGER не легли бы.
# 2. "24 точки" недостаточно, чтобы STL реально сработала: decomposition.py
#    требует MIN_POINTS_FOR_STL=25, а на 25-28 точках ACF-тест сезонности
#    (needs_seasonal_decomposition, A4) не успевает статистически отличить
#    периодичность от сильного тренда (эмпирически проверено — ACF на
#    лаге 12 остаётся <0.4 почти при любой амплитуде сезонности). С 36
#    точками (3 полных годовых цикла) ACF уверенно проходит порог. Без
#    этого пункт "показать что STL реально что-то делает" невыполним в
#    принципе — поэтому 36, не 24.

Запуск из backend/: python -m scripts.generate_demo_timeseries [--wipe]
"""

import argparse
import asyncio
import math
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

DEMO_SLUG = "physical_network_transformation"
MONTHS = 36
SEASONAL_AMPLITUDE = 0.7  # доля от уровня тренда — см. TODO выше
# Один тип источника, не три (задание явно разрешает: "не нужно генерировать
# несколько тем или сложные сценарии — одной ясной серии достаточно"). Заодно
# избегает искусственного разбавления сигнала при делении на 3 части: у трёх
# независимо зашумлённых third-share серий Манн-Кендалл на некоторых не
# находит значимости (SourceAgreement обнуляется), хотя агрегат — чистый
# тренд. Одна серия = SourceAgreement тривиально либо 0, либо 1 (согласны
# сама с собой), без этого артефакта.
SOURCE_TYPES = ["industry_media"]
SOURCE_SHARE = [1.0]
DEMO_MARKER = "[ДЕМО-ДАННЫЕ, синтетическая серия] "

_UPSERT = text(
    """
    INSERT INTO time_series_points
      (theme_slug, month, source_type, mention_count, mention_share,
       sentiment_avg, unique_players, is_demo_data)
    VALUES (:theme_slug, :month, :source_type, :mention_count, NULL,
            :sentiment_avg, :unique_players, true)
    ON CONFLICT (theme_slug, month, source_type) DO UPDATE SET
      mention_count = EXCLUDED.mention_count,
      sentiment_avg = EXCLUDED.sentiment_avg,
      unique_players = EXCLUDED.unique_players,
      is_demo_data = true
    """
)


def _month(offset_back: int) -> date:
    today = date.today().replace(day=1)
    year = today.year + (today.month - 1 - offset_back) // 12
    month = (today.month - 1 - offset_back) % 12 + 1
    return date(year, month, 1)


def _base_mention_count(month_index: int) -> float:
    """Монотонный рост ~3х за период (3 → ~9) + годовая сезонность (синус,
    амплитуда SEASONAL_AMPLITUDE от уровня тренда — см. TODO в шапке файла)."""
    trend = 3.0 + (9.0 - 3.0) * (month_index / (MONTHS - 1))
    seasonal = trend * SEASONAL_AMPLITUDE * math.sin(2 * math.pi * month_index / 12)
    return max(0.5, trend + seasonal)


async def seed(rng: random.Random) -> None:
    exists = await neo4j_client.execute_read(
        "MATCH (t:MarketTheme {slug: $slug}) RETURN count(t) AS n", slug=DEMO_SLUG
    )
    if not exists or not exists[0]["n"]:
        raise SystemExit(
            f"Тема {DEMO_SLUG!r} не найдена в графе — запусти сначала "
            "scripts.seed_ontology (сеет темы из themes.yaml)"
        )

    # themes.yaml related_goal_ids не заполнен ни для одной темы (TODO там же
    # в файле) — без хотя бы одной RELATES_TO->Goal{level:B} BusinessImpact
    # всегда 0 и досье не создаётся ни для одной темы вообще, демо-контур
    # включая. Тот же приём, что seed_demo_history.py уже использовал для
    # demo_deposit_rates — берём ближайшую по смыслу реальную B-цель.
    linked = await neo4j_client.execute_read(
        "MATCH (:MarketTheme {slug: $slug})-[:RELATES_TO]->(:Goal {level:'B'}) "
        "RETURN count(*) AS n",
        slug=DEMO_SLUG,
    )
    if not linked[0]["n"]:
        await neo4j_client.execute_write(
            """
            MATCH (t:MarketTheme {slug: $slug})
            MATCH (g:Goal {level: 'B'}) WHERE g.name CONTAINS 'цифровых продаж'
            WITH t, g LIMIT 1
            MERGE (t)-[:RELATES_TO]->(g)
            """,
            slug=DEMO_SLUG,
        )
        log.info("demo_theme_linked_to_b_goal", theme=DEMO_SLUG)

    async with postgres_client.engine.begin() as conn:
        for i in range(MONTHS):
            base = _base_mention_count(i)
            for source_type, share in zip(SOURCE_TYPES, SOURCE_SHARE, strict=True):
                # ±4%, не ±15% — "небольшой шум" из задания, но не настолько
                # сильный, чтобы утопить откалиброванный ACF-сигнал сезонности
                # (см. TODO выше — с бОльшим шумом ACF на лаге 12 нестабильно
                # проваливается ниже порога 0.4 в зависимости от конкретного
                # шумового драва, STL то применяется, то нет непредсказуемо).
                noisy = base * share * rng.uniform(0.96, 1.04)
                count = max(1, round(noisy))
                await conn.execute(
                    _UPSERT,
                    {
                        "theme_slug": DEMO_SLUG,
                        "month": _month(MONTHS - 1 - i),
                        "source_type": source_type,
                        "mention_count": count,
                        "sentiment_avg": round(-0.2 + rng.uniform(-0.1, 0.1), 3),
                        "unique_players": rng.randint(2, 5),
                    },
                )
    log.info("demo_timeseries_seeded", theme=DEMO_SLUG, months=MONTHS)


async def run_pipeline() -> None:
    """Полный стратегический пайплайн на демо-серии — то же, что делает
    run_strategic_analysis() для реальных тем, но напрямую и с явным выводом
    цифр, чтобы на демо было видно, что математика реально считает."""
    score = await score_theme(DEMO_SLUG, MONTHS)
    print("\n=== Стратегический пайплайн на демо-серии ===")
    print(f"Тема: {DEMO_SLUG}")
    print(f"STL применена: {score.analysis.stl_applied}")
    print(f"Тренд (Манн-Кендалл): {score.analysis.trend}, "
          f"p-value={score.analysis.p_value}")
    print(f"Наклон Сена: {score.analysis.slope}")
    print(f"Structural break: score={score.structural_break_score}, "
          f"index={score.structural_break_index}")
    print(f"Persistence={score.persistence}  Duration={score.duration}  "
          f"SourceAgreement={score.source_agreement}")
    print(f"TrendStrength={score.trend_strength}  BusinessImpact={score.business_impact}")
    print(f"Addressing: {score.addressing}  passed_threshold={score.passed_threshold}")

    if not score.passed_threshold:
        print(
            "\nПорог не пройден (addressing != briefing) — досье не создаётся, "
            "цифры показаны для проверки, что пайплайн честно считает."
        )
        return

    theme_name = "Трансформация розничной сети"
    series = await build_series(DEMO_SLUG, MONTHS)
    narrative = template_narrative(score, theme_name, series)
    # Явная демо-пометка — видна и в списке досье (headline), и в деталях
    # (essence), чтобы на защите было прозрачно: это не находка на реальном
    # рынке, а демонстрация работы математики (см. промпт подготовки к демо).
    narrative["headline"] = DEMO_MARKER + narrative["headline"]
    narrative["essence"] = DEMO_MARKER + narrative["essence"]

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
        narrative=narrative,
        snapshot=series_snapshot(score, series),
    )
    print(f"\nДосье создано: {briefing_id} (headline помечен как демо-данные)")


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
    log.info("demo_timeseries_wiped", theme=DEMO_SLUG)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Демо-тайм-серия стратегического контура")
    parser.add_argument("--wipe", action="store_true")
    args = parser.parse_args()

    if args.wipe:
        await wipe()
    else:
        await seed(random.Random(20260717))
        await run_pipeline()

    await neo4j_client.close()
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
