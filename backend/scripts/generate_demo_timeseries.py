"""Демо-сценарии стратегического контура (T4, подготовка к демо 2026-07-17;
расширено 2026-07-17 вечером — три сценария вместо одного).

Полноценных исторических данных (24+ мес.) для настоящего backtesting нет
и за день не появится — честное ограничение MVP. Цель этого скрипта — не
притвориться, что тренд найден на реальных данных, а показать, что
математический пайплайн (условная STL → Манн-Кендалл → Sen's slope →
Change Point → TrendStrength/BusinessImpact) реально считает, на прозрачно
помеченных демо-точках (is_demo_data=true, миграция 009).

Три сценария показывают три разные грани пайплайна, а не один и тот же
случай трижды:

1. **physical_network_transformation** («Трансформация розничной сети») —
   монотонный рост + годовая сезонность. Реальная тема из themes.yaml
   (выбрана без единого реального сигнала — 0 риска смешения с синтетикой).
   TrendStrength ≈ 1.0 — чистый учебный случай, откуда и начали.

2. **demo_fee_disclosure_shock** («Регуляторное ужесточение раскрытия
   комиссий») — структурный сдвиг: 24 месяца плато, затем резкий скачок
   уровня (регуляторное решение) и новое плато с лёгким затуханием.
   Показывает, зачем нужен Change Point (T3.13) отдельно от Манн-Кендалла —
   ChangePoint.score здесь ≈0.98, доминирует над монотонным сигналом.

3. **demo_loyalty_partnerships_drift** («Партнёрские кэшбэк-программы») —
   слабый, неочевидный рост: небольшой наклон, много шума, три типа
   источников расходятся во мнениях (значим только 1 из 3 по отдельности).
   TrendStrength ≈ 0.666 — едва выше порога 0.6, а не на потолке. Ближе к
   тому, как в реальности выглядит пограничная находка, а не витрина.

Сценарии 2 и 3 — полностью синтетические MarketTheme-узлы, не из
themes.yaml, созданы тем же MERGE-паттерном, что и demo_deposit_rates
(seed_demo_history.py). Специально НЕ переиспользуют реальные темы из
themes.yaml: после недельного реального прогона у каждой такой темы уже
есть 1-3 реальных сигнала (industry_media, тот же source_type, что и у
демо-серий) — подмешивание либо тихо перезаписало бы реальную точку через
ON CONFLICT (theme_slug, month, source_type), либо исказило бы агрегат на
пару процентов. Та же причина, по которой сценарий 1 в своё время выбрал
physical_network_transformation, а не занятую тему.

Все три сценария используют один и тот же принцип подбора параметров:
числа не подогнаны под желаемый вывод произвольно, а эмпирически проверены
скриптом на реальных analyze_trend/compute_structural_break/
compute_source_agreement — то же соображение, что и в T3.12/A4 (см. TODO
ниже про 24 vs 36 точек).

# TODO: продуктовое решение — два отклонения от буквального задания (сценарий
# 1), оба ради его же цели ("показать, что математика реально что-то делает"):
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
#    принципе — поэтому 36, не 24. Сценарии 2 и 3 не сезонные (STL им не
#    нужна), но оставлены на том же окне 36 мес. для единообразия графиков.

Запуск из backend/: python -m scripts.generate_demo_timeseries [--wipe]
"""

import argparse
import asyncio
import math
import random
from dataclasses import dataclass, field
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

MONTHS = 36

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


@dataclass
class Scenario:
    slug: str
    demo_marker: str
    # Только для синтетических тем (is_real_theme=False) — создаются MERGE'ем,
    # как demo_deposit_rates. Для реальной темы (сценарий 1) игнорируются.
    theme_name: str
    theme_description: str
    is_real_theme: bool
    # Ключевое слово для поиска Goal{level:'B'} через CONTAINS — так же, как
    # уже делал сценарий 1 для physical_network_transformation.
    b_goal_keyword: str
    # source_type -> генератор ряда длиной MONTHS
    series_by_source: dict[str, list[float]] = field(default_factory=dict)


def _seasonal_growth_series(rng: random.Random) -> list[float]:
    """Сценарий 1: монотонный рост ~3х + годовая сезонность (не изменено)."""
    seasonal_amplitude = 0.7
    values = []
    for i in range(MONTHS):
        trend = 3.0 + (9.0 - 3.0) * (i / (MONTHS - 1))
        seasonal = trend * seasonal_amplitude * math.sin(2 * math.pi * i / 12)
        base = max(0.5, trend + seasonal)
        noisy = base * rng.uniform(0.96, 1.04)
        values.append(max(0.5, noisy))
    return values


def _structural_break_series(rng: random.Random) -> list[float]:
    """Сценарий 2: плато 24 мес., резкий скачок уровня, новое плато 12 мес.
    Эмпирически: structural_break_score=1.0, persistence≈1.0 тоже (Манн-
    Кендалл честно видит такой большой сдвиг не хуже change-point теста —
    не пытаемся искусственно испортить один тест ради другого), но
    Duration=0.33 — скачок недавний, треть окна. TrendStrength≈1.0.

    ВАЖНО про базовый уровень: 3.0 с ±15% шумом после округления до целого
    mention_count почти всегда даёт одно и то же число (2.55-3.45 → почти
    всегда round=3) — плоский по МОДУЛЮ ряд без реальной вариации соседних
    разностей. Это вырождает MAD-оценку шума в penalty Pelt почти до нуля,
    и Pelt плодит лишние ложные сломы на пустом месте (проверено эмпирически
    на этом же коде — с базой 3.0 ловится break_index≈30, а не настоящий
    скачок на 24-м месяце). Поднят базовый уровень до 6.0/15.0 и шум до
    ±25%/±15% — тогда округление даёт настоящий разброс соседних значений,
    Pelt больше не вырождается, break_index стабильно = 24 на разных seed."""
    values = []
    for i in range(MONTHS):
        if i < 24:
            noisy = 6.0 * rng.uniform(0.75, 1.25)
        else:
            noisy = 15.0 * rng.uniform(0.85, 1.15)
        values.append(max(0.5, noisy))
    return values


def _linear_drift(rng: random.Random, start: float, end: float, noise_frac: float) -> list[float]:
    values = []
    for i in range(MONTHS):
        trend = start + (end - start) * (i / (MONTHS - 1))
        noisy = trend * rng.uniform(1 - noise_frac, 1 + noise_frac)
        values.append(max(0.3, noisy))
    return values


def _weak_growth_series_by_source(seed: int) -> dict[str, list[float]]:
    """Сценарий 3: слабый рост, три источника расходятся во мнениях.
    Эмпирически (seed=10 фиксирован намеренно, не перебирать без причины):
    суммарный ряд — persistence≈1.0, но source_agreement=0.33 (значим
    только industry_media, business_media и regulator_press тест не
    проходят по отдельности) → trend_strength≈0.666, едва выше порога 0.6."""
    configs = [
        ("industry_media", 2.0, 3.0, 0.45),
        ("business_media", 1.2, 1.8, 0.60),
        ("regulator_press", 0.8, 1.0, 0.90),
    ]
    return {
        source_type: _linear_drift(random.Random(seed + 100 + j), start, end, noise)
        for j, (source_type, start, end, noise) in enumerate(configs)
    }


def _build_scenarios() -> list[Scenario]:
    return [
        Scenario(
            slug="physical_network_transformation",
            demo_marker="[ДЕМО-ДАННЫЕ, синтетическая серия] ",
            theme_name="",
            theme_description="",
            is_real_theme=True,
            b_goal_keyword="цифровых продаж",
            series_by_source={"industry_media": _seasonal_growth_series(random.Random(20260717))},
        ),
        Scenario(
            slug="demo_fee_disclosure_shock",
            demo_marker="[ДЕМО-ДАННЫЕ, структурный сдвиг] ",
            theme_name="[ДЕМО] Регуляторное ужесточение раскрытия комиссий",
            theme_description=(
                "Синтетическая тема: демонстрация Change Point Detection (T3.13) "
                "на резком, необратимом сдвиге уровня после решения регулятора"
            ),
            is_real_theme=False,
            b_goal_keyword="регулятора",
            series_by_source={"industry_media": _structural_break_series(random.Random(4242))},
        ),
        Scenario(
            slug="demo_loyalty_partnerships_drift",
            demo_marker="[ДЕМО-ДАННЫЕ, слабый/неочевидный тренд] ",
            theme_name="[ДЕМО] Партнёрские кэшбэк-программы",
            theme_description=(
                "Синтетическая тема: демонстрация пограничного случая — слабый "
                "рост, источники расходятся во мнениях, порог пройден не с "
                "запасом"
            ),
            is_real_theme=False,
            b_goal_keyword="лояльности",
            series_by_source=_weak_growth_series_by_source(seed=10),
        ),
    ]


async def _ensure_theme(scenario: Scenario) -> None:
    if scenario.is_real_theme:
        exists = await neo4j_client.execute_read(
            "MATCH (t:MarketTheme {slug: $slug}) RETURN count(t) AS n", slug=scenario.slug
        )
        if not exists or not exists[0]["n"]:
            raise SystemExit(
                f"Тема {scenario.slug!r} не найдена в графе — запусти сначала "
                "scripts.seed_ontology (сеет темы из themes.yaml)"
            )
    else:
        await neo4j_client.execute_write(
            "MERGE (t:MarketTheme {slug: $slug}) SET t.name = $name, t.description = $desc",
            slug=scenario.slug,
            name=scenario.theme_name,
            desc=scenario.theme_description,
        )

    linked = await neo4j_client.execute_read(
        "MATCH (:MarketTheme {slug: $slug})-[:RELATES_TO]->(:Goal {level:'B'}) "
        "RETURN count(*) AS n",
        slug=scenario.slug,
    )
    if not linked[0]["n"]:
        await neo4j_client.execute_write(
            """
            MATCH (t:MarketTheme {slug: $slug})
            MATCH (g:Goal {level: 'B'}) WHERE g.name CONTAINS $keyword
            WITH t, g LIMIT 1
            MERGE (t)-[:RELATES_TO]->(g)
            """,
            slug=scenario.slug,
            keyword=scenario.b_goal_keyword,
        )
        log.info("demo_theme_linked_to_b_goal", theme=scenario.slug)


async def seed_scenario(scenario: Scenario) -> None:
    await _ensure_theme(scenario)

    aux_rng = random.Random(hash(scenario.slug) & 0xFFFFFFFF)
    async with postgres_client.engine.begin() as conn:
        for i in range(MONTHS):
            for source_type, series in scenario.series_by_source.items():
                count = max(1, round(series[i]))
                await conn.execute(
                    _UPSERT,
                    {
                        "theme_slug": scenario.slug,
                        "month": _month(MONTHS - 1 - i),
                        "source_type": source_type,
                        "mention_count": count,
                        "sentiment_avg": round(-0.2 + aux_rng.uniform(-0.1, 0.1), 3),
                        "unique_players": aux_rng.randint(2, 5),
                    },
                )
    log.info("demo_timeseries_seeded", theme=scenario.slug, months=MONTHS)


async def run_pipeline(scenario: Scenario, theme_display_name: str) -> None:
    """Полный стратегический пайплайн на демо-серии — то же, что делает
    run_strategic_analysis() для реальных тем, но напрямую и с явным выводом
    цифр, чтобы было видно, что математика реально считает."""
    score = await score_theme(scenario.slug, MONTHS)
    print(f"\n=== Стратегический пайплайн: {scenario.slug} ===")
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

    series = await build_series(scenario.slug, MONTHS)
    narrative = template_narrative(score, theme_display_name, series)
    # Явная демо-пометка — видна и в списке досье (headline), и в деталях
    # (essence), чтобы на защите было прозрачно: это не находка на реальном
    # рынке, а демонстрация работы математики.
    narrative["headline"] = scenario.demo_marker + narrative["headline"]
    narrative["essence"] = scenario.demo_marker + narrative["essence"]

    briefing_id = await save_briefing(
        theme_slug=scenario.slug,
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


_THEME_DISPLAY_NAMES = {
    "physical_network_transformation": "Трансформация розничной сети",
    "demo_fee_disclosure_shock": "Регуляторное ужесточение раскрытия комиссий",
    "demo_loyalty_partnerships_drift": "Партнёрские кэшбэк-программы",
}


async def wipe_scenario(scenario: Scenario) -> None:
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM time_series_points WHERE theme_slug = :slug"),
            {"slug": scenario.slug},
        )
        await conn.execute(
            text("DELETE FROM strategic_briefings WHERE theme_slug = :slug"),
            {"slug": scenario.slug},
        )
    if not scenario.is_real_theme:
        # Синтетический узел темы — удаляем целиком (как demo_deposit_rates).
        # Реальную тему (сценарий 1) не трогаем, она из themes.yaml.
        await neo4j_client.execute_write(
            "MATCH (t:MarketTheme {slug: $slug}) DETACH DELETE t", slug=scenario.slug
        )
    log.info("demo_timeseries_wiped", theme=scenario.slug)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Демо-сценарии стратегического контура")
    parser.add_argument("--wipe", action="store_true")
    args = parser.parse_args()

    scenarios = _build_scenarios()
    if args.wipe:
        for scenario in scenarios:
            await wipe_scenario(scenario)
    else:
        for scenario in scenarios:
            await seed_scenario(scenario)
            await run_pipeline(scenario, _THEME_DISPLAY_NAMES[scenario.slug])

    await neo4j_client.close()
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
