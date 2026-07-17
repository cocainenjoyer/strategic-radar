"""Полный пересчёт time_series_points из графа сигналов (A3).

В отличие от run_strategic_analysis() (пересчитывает тему по расписанию
поверх текущих строк, upsert), этот скрипт для каждой темы С СИГНАЛАМИ В
ГРАФЕ сначала полностью очищает её строки в time_series_points, затем
пересчитывает с нуля. Это важно после ретроактивного изменения данных —
например, когда сигнал задним числом помечается is_duplicate_of/
excluded_from_timeseries (A2) или после массовой переэкстракции: upsert-
подход refresh_time_series() не обнулит точку месяца, если ВСЕ её сигналы
стали исключены (строка просто перестаёт приходить из графа и остаётся в
Postgres устаревшей). Wipe+rebuild по теме устраняет этот класс рассинхрона.

ВАЖНО: темы без единого Signal-узла в графе (например, demo_deposit_rates —
24 месяца синтетики заведены НАПРЯМУЮ в time_series_points скриптом
seed_demo_history.py, без Signal) этот скрипт не трогает вообще — пересчитывать
их не из чего, и удалять ручные/демо-данные он не должен.

Запускать вручную после:
- ретроспективного бэкфилла исторических документов (T3.3 — скрипт бэкфилла
  ещё не реализован; # TODO: добавить вызов rebuild_main() в конец скрипта
  бэкфилла, когда он появится)
- массовой переэкстракции / смены порога confidence
- вручную при подозрении на рассинхрон time_series_points с графом

Запуск из backend/: python -m scripts.rebuild_time_series
"""

import asyncio

import structlog
from sqlalchemy import text

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client
from app.layer4_analytics.time_series import refresh_time_series

log = structlog.get_logger()

# Только темы, у которых ЕСТЬ хотя бы один сигнал в графе — иначе это темы
# без сигнальной истории (например, demo_deposit_rates: 24 месяца синтетики
# заведены напрямую в time_series_points скриптом seed_demo_history.py, без
# единого Signal-узла). Пересчитывать их "из сигналов" нечем и не нужно —
# полный wipe+rebuild должен трогать только строки тем, реально имеющих
# сигнальную историю, а не стирать ручные/синтетические данные.
_FETCH_THEMES_WITH_SIGNALS = """
MATCH (t:MarketTheme)<-[:BELONGS_TO_THEME]-(:Signal)
RETURN DISTINCT t.slug AS slug ORDER BY t.slug
"""
_WIPE_THEME = text("DELETE FROM time_series_points WHERE theme_slug = :slug")


async def rebuild_main() -> dict[str, int]:
    slugs = [
        r["slug"] for r in await neo4j_client.execute_read(_FETCH_THEMES_WITH_SIGNALS)
    ]
    total_points = 0
    for slug in slugs:
        async with postgres_client.engine.begin() as conn:
            await conn.execute(_WIPE_THEME, {"slug": slug})
        points = await refresh_time_series(slug)
        total_points += points
        log.info("theme_rebuilt", theme=slug, points=points)

    result = {"themes": len(slugs), "points": total_points}
    log.info("time_series_rebuild_done", **result)
    return result


async def main() -> None:
    result = await rebuild_main()
    print(f"Пересчитано тем: {result['themes']}, точек тайм-серии: {result['points']}")
    await neo4j_client.close()
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
