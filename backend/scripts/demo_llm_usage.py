"""Демонстрация мониторинга потребления токенов GigaChat (без креденшелов).

«Один проход» = один документ через тактический контур:
  1. extract   — промпт извлечения по реальному документу Frank Media
  2. recommend — промпт рекомендации по прошедшей порог угрозе
плюс разовая операция embeddings (дубли/связывание целей).

Промпты собираются продакшен-кодом (реальные размеры), токены — оценка
~3 символа/токен (см. app/layer2_extract/usage.py), записываются в
llm_usage с is_estimate=true. С реальными креденшелами те же записи
делает сам клиент — уже с точными значениями из usage ответа API.

Запуск из backend/: python -m scripts.demo_llm_usage
"""

import asyncio
import json
from datetime import date

from sqlalchemy import text

from app.config import settings
from app.layer1_ingest.models import RawDocument
from app.layer2_extract.extractor import build_prompt as build_extract_prompt
from app.layer2_extract.usage import estimate_tokens, record_usage, usage_summary
from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client
from app.layer4_analytics.tactical_scorer import PortfolioAnalysis, ScoredThreat
from app.layer5_recommend.recommender import (
    build_prompt as build_recommend_prompt,
)
from app.layer5_recommend.recommender import (
    template_recommendation,
)

# Типичный JSON-выход извлечения — оценка completion-токенов
TYPICAL_EXTRACTION_OUTPUT = json.dumps(
    {
        "signal": {
            "type": "rate_change",
            "date": "2026-07-07",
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
    },
    ensure_ascii=False,
)

THREAT = ScoredThreat(
    signal_id="demo-usage",
    signal_type="rate_change",
    signal_date=date.today(),
    raw_snippet="Т-Банк повысил ставку по накопительному счёту до 18% годовых",
    source_url="https://frankmedia.ru/demo",
    competitor="Т-Банк",
    competitor_product="накопительный счёт",
    competitor_value=18.0,
    our_product="накопительный счёт",
    our_value=14.0,
    polarity="higher_is_threat",
    goal_id=200,
    goal_name="Увеличить портфель вкладов",
    goal_level="B-1",
    impact=0.8,
    freshness=1.0,
    credibility=0.8,
    proximity=0.625,
    score=0.805,
    passed_threshold=True,
    stale=False,
    portfolio=PortfolioAnalysis(
        substitutes=["срочный вклад"], net_effect=0.8, verdict="эффект положительный"
    ),
)


async def _sample_document() -> tuple[RawDocument, list[int]]:
    """Медианный по длине реальный документ Frank Media + все длины текстов."""
    lengths_query = text(
        "SELECT length(raw_text) AS n FROM raw_documents "
        "WHERE source_id = 'frank_media' ORDER BY n"
    )
    median_query = text(
        """
        SELECT source_id, source_type, url, url_hash, title, raw_text, date_published
        FROM raw_documents WHERE source_id = 'frank_media'
        ORDER BY length(raw_text)
        OFFSET (SELECT count(*) / 2 FROM raw_documents WHERE source_id = 'frank_media')
        LIMIT 1
        """
    )
    async with postgres_client.engine.connect() as conn:
        lengths = [r[0] for r in (await conn.execute(lengths_query)).all()]
        row = (await conn.execute(median_query)).mappings().first()
    if row is None:
        raise SystemExit(
            "В raw_documents нет документов Frank Media — сначала "
            "python -m scripts.test_parser --source-id frank_media --save"
        )
    return RawDocument(**dict(row)), lengths


async def main() -> None:
    document, lengths = await _sample_document()

    # --- 1. extract: на каждый документ
    extract_prompt = build_extract_prompt(document)
    extract_in = estimate_tokens(extract_prompt)
    # Константная часть промпта (инструкции, few-shot) без текста документа
    template_tokens = extract_in - estimate_tokens(f"{document.title}\n\n{document.raw_text}")
    extract_out = estimate_tokens(TYPICAL_EXTRACTION_OUTPUT)
    await record_usage(
        operation="extract",
        model=settings.gigachat_model,
        prompt_tokens=extract_in,
        completion_tokens=extract_out,
        is_estimate=True,
        correlation_id=document.url,
    )

    # --- 2. recommend: только для угроз выше порога
    recommend_prompt = build_recommend_prompt(THREAT)
    recommend_out_text = template_recommendation(THREAT).model_dump_json()
    recommend_in = estimate_tokens(recommend_prompt)
    recommend_out = estimate_tokens(recommend_out_text)
    await record_usage(
        operation="recommend",
        model=settings.gigachat_model,
        prompt_tokens=recommend_in,
        completion_tokens=recommend_out,
        is_estimate=True,
        correlation_id=THREAT.signal_id,
    )

    # --- 3. embeddings: разовая операция по графу целей (дубли, связи уровней)
    rows = await neo4j_client.execute_read(
        "MATCH (g:Goal) WHERE g.name IS NOT NULL RETURN g.name AS name"
    )
    goal_names = [r["name"] for r in rows]
    embed_tokens = sum(estimate_tokens(n) for n in goal_names)
    await record_usage(
        operation="embeddings",
        model=settings.gigachat_embeddings_model,
        prompt_tokens=embed_tokens,
        is_estimate=True,
        correlation_id=f"goals:{len(goal_names)}",
    )

    per_document = extract_in + extract_out
    per_card = recommend_in + recommend_out

    print("\n=== Расход токенов на один проход (оценка ~3 символа/токен) ===\n")
    print(f"Медианный документ: {document.title!r} ({len(document.raw_text)} символов; "
          f"по выборке из {len(lengths)} статей: min {min(lengths)}, max {max(lengths)})")
    print(f"1. extract   : prompt ~{extract_in:>5} (из них ~{template_tokens} — "
          f"инструкции и few-shot), completion ~{extract_out:>4} "
          f"→ ~{per_document} токенов (на каждый документ)")
    print(f"2. recommend : prompt ~{recommend_in:>5}, completion ~{recommend_out:>4} "
          f"→ ~{per_card} токенов (на каждую карточку выше порога)")
    print(f"3. embeddings: ~{embed_tokens} токенов на {len(goal_names)} целей "
          "(разовая операция, не на каждый документ)")

    # Средний документ выборки: константа промпта + средняя длина текста
    avg_doc = template_tokens + estimate_tokens("x" * int(sum(lengths) / len(lengths)))
    avg_per_document = avg_doc + extract_out
    docs_per_day, cards_per_day = 60, 5
    daily = docs_per_day * avg_per_document + cards_per_day * per_card
    print(f"\nЭкстраполяция по средней длине статьи "
          f"({int(sum(lengths) / len(lengths))} символов → ~{avg_per_document} ток/док): "
          f"{docs_per_day} док/день + {cards_per_day} карточек/день "
          f"→ ~{daily:,} ток/день, ~{daily * 30:,} ток/мес".replace(",", " "))

    print("\n=== Сводка мониторинга (llm_usage за 1 день) ===\n")
    for row in await usage_summary(days=1):
        estimate_mark = " (оценка)" if row["has_estimates"] else ""
        print(f"  {row['operation']:<12} calls={row['calls']:<3} "
              f"prompt={row['prompt_tokens']:<7} completion={row['completion_tokens']:<6} "
              f"total={row['total_tokens']}{estimate_mark}")
    print("\nТот же агрегат отдаёт GET /api/admin/llm-usage?days=N")

    await neo4j_client.close()
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
