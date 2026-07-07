"""Сквозная демонстрация тактического контура (Неделя 2).

Синтетический пресс-релиз проходит продакшен-путь целиком, кроме
LLM-извлечения (вместо GigaChat — готовый ExtractionResult, как его
вернула бы модель): writer → граф → скоринг → рекомендация → PostgreSQL.

Запуск из backend/: python -m scripts.demo_tactical
"""

import asyncio
from datetime import date

import structlog

from app.layer1_ingest.models import RawDocument
from app.layer1_ingest.sources import load_sources
from app.layer2_extract.models import ExtractionResult
from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client
from app.layer3_graph.writer import write_extraction
from app.layer4_analytics.tactical_scorer import score_signal
from app.layer5_recommend.recommender import generate_recommendation
from app.layer5_recommend.repository import save_recommendation

log = structlog.get_logger()

DOCUMENT = RawDocument(
    source_id="frank_media",
    source_type="industry_media",
    url="https://frankmedia.ru/demo-tactical-001",
    title="Т-Банк повысил ставку по накопительному счёту до 18%",
    raw_text=(
        "Т-Банк объявил о повышении ставки по накопительному счёту до 18% годовых "
        "для массовых розничных клиентов. Действует с 10 июля."
    ),
    date_published=date.today(),
)

# Как это вернула бы GigaChat по промпту extract.md
EXTRACTION = ExtractionResult.model_validate(
    {
        "signal": {
            "type": "rate_change",
            "date": str(date.today()),
            "sentiment": "aggressive_move",
            "themes": ["deposit_rates_competition"],
            "raw_snippet": "Т-Банк повысил ставку по накопительному счёту до 18% годовых",
        },
        "entities": [
            {"type": "Competitor", "name": "Т-Банк", "attributes": {}},
            {
                "type": "Product",
                "name": "накопительный счёт",
                "attributes": {"category": "savings_account"},
            },
            {
                "type": "NumericFact",
                "name": "ставка 18%",
                "attributes": {"value": 18.0, "unit": "%", "kind": "rate"},
            },
            {"type": "Segment", "name": "массовая розница", "attributes": {}},
        ],
        "relations": [
            {"from": "Т-Банк", "type": "LAUNCHED", "to": "накопительный счёт"},
            {"from": "накопительный счёт", "type": "HAS_RATE", "to": "ставка 18%"},
            {"from": "накопительный счёт", "type": "TARGETS", "to": "массовая розница"},
        ],
    }
)


async def main() -> None:
    source = next(s for s in load_sources(only_enabled=False) if s.id == "frank_media")

    signal_id = await write_extraction(DOCUMENT, EXTRACTION, source)
    print(f"\n1. Сигнал в графе: {signal_id}")

    threats = await score_signal(signal_id)
    print(f"2. Путей до целей: {len(threats)}")
    for threat in threats:
        print(
            f"   → цель «{threat.goal_name}» ({threat.goal_level}): "
            f"score={threat.score} (impact={threat.impact}, fresh={threat.freshness}, "
            f"cred={threat.credibility}, prox={threat.proximity}) "
            f"{'ПРОШЁЛ ПОРОГ' if threat.passed_threshold else 'ниже порога'}"
        )

    saved = 0
    for threat in threats:
        if not threat.passed_threshold:
            continue
        recommendation = await generate_recommendation(threat, llm=None)
        rec_id = await save_recommendation(threat, recommendation)
        saved += 1
        print(f"\n3. Карточка {rec_id}: {recommendation.headline}")
        for variant in recommendation.variants:
            marker = "★" if variant.is_recommended else " "
            print(f"   {marker} {variant.label}: {variant.description}")
        if threat.portfolio:
            print(f"   Портфель: {threat.portfolio.verdict}")
        print(f"   Первоисточник: {threat.source_url}")

    if not saved:
        print("Ни одна угроза не прошла порог — карточек нет")
    await neo4j_client.close()
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
