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
        "MATCH (sig:Signal {signal_id: $id})-[:BELONGS_TO_THEME]->(t) RETURN t.slug AS slug",
        id=signal_id,
    )
    assert rows == [{"slug": "deposit_rates_competition"}]

    # MENTIONS: два узла (конкурент и продукт), NumericFact не упоминается
    rows = await neo4j_client.execute_read(
        "MATCH (sig:Signal {signal_id: $id})-[:MENTIONS]->(e) RETURN count(e) AS n",
        id=signal_id,
    )
    assert rows[0]["n"] == 2
