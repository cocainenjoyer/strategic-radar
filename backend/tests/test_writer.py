"""Интеграционный тест писателя: извлечение → граф → проверка → очистка."""

from collections.abc import AsyncIterator
from datetime import date

import pytest

from app.layer1_ingest.models import RawDocument, SourceConfig
from app.layer2_extract.models import ExtractionResult
from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.writer import write_extraction

DOCUMENT = RawDocument(
    source_id="frank_media",
    source_type="industry_media",
    url="https://frankmedia.ru/writer-test",
    title="тест",
    raw_text="тест",
    date_published=date(2026, 7, 6),
)

SOURCE = SourceConfig(
    id="frank_media",
    name="Frank Media",
    url="https://frankmedia.ru/feed-writer-test",
    source_type="industry_media",
    credibility=0.8,
    parser="rss",
    fetch_interval_minutes=120,
)

EXTRACTION = ExtractionResult.model_validate(
    {
        "signal": {
            "type": "rate_change",
            "date": "2026-07-06",
            "sentiment": "aggressive_move",
            "themes": ["deposit_rates_competition"],
            "raw_snippet": "Райтертест повысил ставку до 18%",
        },
        "entities": [
            {"type": "Competitor", "name": "Райтертест Банк", "attributes": {}},
            {"type": "Product", "name": "вклад райтертест", "attributes": {}},
            {
                "type": "NumericFact",
                "name": "ставка райтертест 18%",
                "attributes": {"value": 18.0, "unit": "%", "kind": "rate"},
            },
        ],
        "relations": [
            {"from": "Райтертест Банк", "type": "LAUNCHED", "to": "вклад райтертест"},
            {"from": "вклад райтертест", "type": "HAS_RATE", "to": "ставка райтертест 18%"},
            # эндпоинт не существует — связь должна быть молча пропущена
            {"from": "Райтертест Банк", "type": "PARTNERED_WITH", "to": "не существует"},
        ],
    }
)


@pytest.fixture
async def cleanup(neo4j_available: bool) -> AsyncIterator[None]:
    yield
    await neo4j_client.execute_write(
        """
        MATCH (n)
        WHERE (n.canonical_name IS NOT NULL AND n.canonical_name CONTAINS 'райтертест')
           OR (n.name IS NOT NULL AND toString(n.name) CONTAINS 'райтертест')
           OR (n.source_url IS NOT NULL AND n.source_url CONTAINS 'writer-test')
           OR (n.url IS NOT NULL AND n.url CONTAINS 'writer-test')
        DETACH DELETE n
        """
    )


async def test_write_extraction_full_trace(cleanup: None) -> None:
    signal_id = await write_extraction(DOCUMENT, EXTRACTION, SOURCE)

    # Сигнал с трассируемостью до первоисточника
    rows = await neo4j_client.execute_read(
        """
        MATCH (sig:Signal {signal_id: $id})-[:CAME_FROM]->(src:Source)
        RETURN sig.source_url AS doc_url, sig.type AS type, src.credibility AS credibility
        """,
        id=signal_id,
    )
    assert rows[0]["doc_url"] == DOCUMENT.url
    assert rows[0]["type"] == "rate_change"
    assert rows[0]["credibility"] == 0.8

    # Сущности канонизированы, владелец продукта — из LAUNCHED
    rows = await neo4j_client.execute_read(
        """
        MATCH (c:Competitor {canonical_name: 'райтертест'})-[:LAUNCHED]->(p:Product)
        RETURN p.canonical_name AS product, p.owner AS owner
        """
    )
    assert rows == [{"product": "вклад райтертест", "owner": "райтертест"}]

    # Числовой факт со значением, тема привязана
    rows = await neo4j_client.execute_read(
        """
        MATCH (:Product {canonical_name: 'вклад райтертест'})-[:HAS_RATE]->(f:NumericFact)
        RETURN f.value AS value, f.unit AS unit
        """
    )
    assert rows == [{"value": 18.0, "unit": "%"}]

    rows = await neo4j_client.execute_read(
        "MATCH (sig:Signal {signal_id: $id})-[r:BELONGS_TO_THEME]->(t) "
        "RETURN t.slug AS slug, r.confidence AS confidence",
        id=signal_id,
    )
    # Старый формат themes: ["slug"] коэрсится в confidence=1.0 (обратная совместимость)
    assert rows == [{"slug": "deposit_rates_competition", "confidence": 1.0}]

    # A1: трассируемость извлечения — момент и версия промпта
    rows = await neo4j_client.execute_read(
        "MATCH (sig:Signal {signal_id: $id}) "
        "RETURN sig.extracted_at IS NOT NULL AS has_extracted_at, "
        "sig.extractor_version AS extractor_version",
        id=signal_id,
    )
    assert rows[0]["has_extracted_at"] is True
    assert rows[0]["extractor_version"] is not None and len(rows[0]["extractor_version"]) == 12

    # MENTIONS: конкурент, продукт и NumericFact (T4, Часть B — без этого
    # нельзя отличить числовой факт ИЗ ЭТОГО сигнала от других исторических)
    rows = await neo4j_client.execute_read(
        "MATCH (sig:Signal {signal_id: $id})-[:MENTIONS]->(e) RETURN labels(e)[0] AS label",
        id=signal_id,
    )
    assert sorted(r["label"] for r in rows) == ["Competitor", "NumericFact", "Product"]


async def test_product_category_normalization(cleanup: None) -> None:
    """Пустая строка или невалидный код категории (мимо закрытого списка,
    LLM иногда возвращает такое несмотря на промпт) — не пишутся как есть,
    а обнуляются в None. Повторное упоминание с валидной категорией её
    ДОЗАПИСЫВАЕТ (раньше ON CREATE SET писал категорию только при первом
    создании узла — плохая первая категория оставалась навсегда)."""
    bad_extraction = ExtractionResult.model_validate(
        {
            "signal": {
                "type": "other", "date": "2026-07-06", "sentiment": "neutral",
                "themes": [], "raw_snippet": "тест нормализации категории",
            },
            "entities": [
                {"type": "Competitor", "name": "райтертест конкурент2", "attributes": {}},
                {"type": "Product", "name": "райтертест продукт категория",
                 "attributes": {"category": ""}},
            ],
            "relations": [
                {"from": "райтертест конкурент2", "type": "LAUNCHED",
                 "to": "райтертест продукт категория"},
            ],
        }
    )
    await write_extraction(DOCUMENT, bad_extraction, SOURCE)
    rows = await neo4j_client.execute_read(
        "MATCH (p:Product {canonical_name: 'райтертест продукт категория'}) "
        "RETURN p.category AS category"
    )
    assert rows == [{"category": None}]

    good_extraction = ExtractionResult.model_validate(
        {
            "signal": {
                "type": "other", "date": "2026-07-06", "sentiment": "neutral",
                "themes": [], "raw_snippet": "тест нормализации категории 2",
            },
            "entities": [
                {"type": "Competitor", "name": "райтертест конкурент2", "attributes": {}},
                {"type": "Product", "name": "райтертест продукт категория",
                 "attributes": {"category": "mortgage"}},
            ],
            "relations": [
                {"from": "райтертест конкурент2", "type": "LAUNCHED",
                 "to": "райтертест продукт категория"},
            ],
        }
    )
    await write_extraction(DOCUMENT, good_extraction, SOURCE)
    rows = await neo4j_client.execute_read(
        "MATCH (p:Product {canonical_name: 'райтертест продукт категория'}) "
        "RETURN p.category AS category"
    )
    assert rows == [{"category": "mortgage"}]
