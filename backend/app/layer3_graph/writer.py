"""Запись валидированного результата извлечения в Neo4j (T2.7).

Одна атомарная транзакция на документ: либо весь сигнал с сущностями
и связями, либо ничего. Канонизация имён — до записи. У сигнала всегда
есть source_url и signal_id (трассируемость).
"""

import uuid
from datetime import UTC, datetime

import structlog

from app.layer1_ingest.models import RawDocument, SourceConfig
from app.layer2_extract.canonicalizer import canonicalize
from app.layer2_extract.extractor import extractor_version
from app.layer2_extract.models import ExtractedEntity, ExtractionResult
from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

# Закрытый список — держать в синхроне с data/seed/prompts/extract.md и
# data/seed/own_products.yaml. Категория вне списка (в т.ч. "" — LLM иногда
# возвращает пустую строку вместо отсутствия ключа) обнуляется в None:
# _comparable_categories() в tactical_scorer.py считает None автоматически
# сравнимой, а вот "" или выдуманный код навсегда ломает сравнение.
KNOWN_PRODUCT_CATEGORIES = {
    "savings_account", "term_deposit", "consumer_loan", "credit_card",
    "debit_card", "mortgage", "auto_loan", "brokerage",
}


def _normalize_category(raw: object) -> str | None:
    return raw if raw in KNOWN_PRODUCT_CATEGORIES else None


# Куда MENTIONS ведёт напрямую через этот генерический блок. NumericFact
# получает MENTIONS отдельной веткой ниже (свой match-ключ uuid, не
# canonical_name) — без него нет надёжного способа отличить "числовой факт
# ИЗ ЭТОГО сигнала" от любого другого исторического SET_RATE того же
# Regulator (тот же класс проблемы, что и с LAUNCHED у Competitor в
# конкурентном сценарии — общий узел копит связи по всем сигналам, где
# упоминался; T4, Часть B).
MENTIONABLE = {"Competitor", "Product", "Segment", "Regulator", "Person"}

# Разрешённые связи: тип → (метка from, метка to).
# LED_BY есть в промпте, но нет в ONTOLOGY.md — пишем как есть.
# TODO: продуктовое решение — обсудить с командой: добавить LED_BY в онтологию
# или убрать из промпта.
RELATION_ENDPOINTS = {
    "LAUNCHED": ("Competitor", "Product"),
    "HAS_RATE": ("Product", "NumericFact"),
    "TARGETS": ("Product", "Segment"),
    "REGULATES": ("Regulator", None),  # None — Product или Segment
    "PARTNERED_WITH": ("Competitor", "Competitor"),
    "LED_BY": ("Competitor", "Person"),
    "SET_RATE": ("Regulator", "NumericFact"),
}


def _entity_key(entity_type: str, canonical: str, owner: str | None = None) -> tuple[str, ...]:
    return (entity_type, canonical, owner or "")


class _Graph:
    """Подготовленные к записи узлы и рёбра с каноническими именами."""

    def __init__(self, extraction: ExtractionResult) -> None:
        self.canonical: dict[str, str] = {}  # исходное имя → каноническое
        self.entities: dict[str, ExtractedEntity] = {}  # исходное имя → сущность
        self.owners: dict[str, str] = {}  # канонический продукт → канонический владелец
        self.fact_ids: dict[str, str] = {}  # исходное имя NumericFact → uuid

        for entity in extraction.entities:
            self.entities[entity.name] = entity
            self.canonical[entity.name] = (
                canonicalize(entity.name) if entity.type != "NumericFact" else entity.name
            )
            if entity.type == "NumericFact":
                self.fact_ids[entity.name] = str(uuid.uuid4())

        for relation in extraction.relations:
            if relation.type == "LAUNCHED":
                launcher = self.canonical.get(relation.from_)
                product = self.canonical.get(relation.to)
                if launcher and product:
                    self.owners[product] = launcher

    def product_owner(self, name: str) -> str:
        return self.owners.get(self.canonical.get(name, name), "unknown")


async def write_extraction(
    document: RawDocument, extraction: ExtractionResult, source: SourceConfig
) -> str:
    """Пишет сигнал в граф, возвращает signal_id."""
    graph = _Graph(extraction)
    signal_id = str(uuid.uuid4())

    confident_themes = extraction.signal.confident_themes()
    confident_slugs = [t.slug for t in confident_themes]
    theme_status = "classified" if confident_slugs else "unclassified"

    async with neo4j_client.session() as session:
        tx = await session.begin_transaction()
        try:
            await tx.run(
                """
                MERGE (src:Source {url: $source_url})
                SET src.source_type = $source_type, src.credibility = $credibility
                CREATE (sig:Signal {
                    signal_id: $signal_id, type: $type, date: date($date),
                    source_url: $doc_url, sentiment: $sentiment,
                    raw_snippet: $raw_snippet, theme_slugs: $themes,
                    theme_status: $theme_status,
                    theme_confidence: $theme_confidence,
                    extracted_at: datetime($extracted_at),
                    extractor_version: $extractor_version
                })
                CREATE (sig)-[:CAME_FROM]->(src)
                """,
                source_url=source.url,
                source_type=source.source_type,
                credibility=source.credibility,
                signal_id=signal_id,
                type=extraction.signal.type,
                date=str(extraction.signal.date),
                doc_url=document.url,
                sentiment=extraction.signal.sentiment,
                raw_snippet=extraction.signal.raw_snippet,
                themes=confident_slugs,
                theme_status=theme_status,
                theme_confidence=round(extraction.signal.max_confidence, 4),
                extracted_at=datetime.now(UTC).isoformat(),
                extractor_version=extractor_version(),
            )

            # Ребро темы — только для уверенных тем, с их СВОЕЙ confidence
            # (A1: сигнал может относиться к нескольким темам с разной
            # уверенностью, не только с максимумом на самом узле). Неклас-
            # сифицированные сигналы остаются без BELONGS_TO_THEME (корзина
            # discovery).
            for theme in confident_themes:
                await tx.run(
                    """
                    MATCH (sig:Signal {signal_id: $signal_id}), (t:MarketTheme {slug: $slug})
                    MERGE (sig)-[r:BELONGS_TO_THEME]->(t)
                    SET r.confidence = $confidence
                    """,
                    signal_id=signal_id,
                    slug=theme.slug,
                    confidence=round(theme.confidence, 4),
                )

            for entity in extraction.entities:
                await _write_entity(tx, signal_id, entity, graph)

            for relation in extraction.relations:
                await _write_relation(tx, relation, graph)

            await tx.commit()
        finally:
            await tx.close()

    log.info(
        "signal_written",
        signal_id=signal_id,
        source_url=document.url,
        entities=len(extraction.entities),
        relations=len(extraction.relations),
    )
    return signal_id


async def _write_entity(tx, signal_id: str, entity: ExtractedEntity, graph: _Graph) -> None:  # type: ignore[no-untyped-def]
    canonical = graph.canonical[entity.name]
    if entity.type == "NumericFact":
        await tx.run(
            """
            CREATE (:NumericFact {
                uuid: $uuid, name: $name, kind: $kind, value: $value, unit: $unit
            })
            """,
            uuid=graph.fact_ids[entity.name],
            name=entity.name,
            kind=entity.attributes.get("kind"),
            value=entity.attributes.get("value"),
            unit=entity.attributes.get("unit"),
        )
        # MENTIONS от Signal (T4, Часть B) — CREATE, не MERGE, как у остальных
        # entity-веток: NumericFact никогда не разделяется между сигналами
        # (свой uuid на каждое извлечение), поэтому связь всегда новая.
        await tx.run(
            """
            MATCH (e:NumericFact {uuid: $uuid}), (sig:Signal {signal_id: $signal_id})
            CREATE (sig)-[:MENTIONS]->(e)
            """,
            uuid=graph.fact_ids[entity.name],
            signal_id=signal_id,
        )
        return

    if entity.type == "Product":
        await tx.run(
            """
            MERGE (p:Product {canonical_name: $name, owner: $owner})
            ON CREATE SET p.first_seen_at = date()
            SET p.category = coalesce($category, p.category)
            """,
            name=canonical,
            owner=graph.product_owner(entity.name),
            category=_normalize_category(entity.attributes.get("category")),
        )
        match = "MATCH (e:Product {canonical_name: $name, owner: $owner})"
        params = {"name": canonical, "owner": graph.product_owner(entity.name)}
    elif entity.type == "Segment":
        await tx.run("MERGE (:Segment {name: $name})", name=canonical)
        match = "MATCH (e:Segment {name: $name})"
        params = {"name": canonical}
    else:  # Competitor | Regulator | Person
        await tx.run(
            f"""
            MERGE (e:{entity.type} {{canonical_name: $name}})
            ON CREATE SET e.aliases = [$alias]
            ON MATCH SET e.aliases = CASE
                WHEN NOT $alias IN coalesce(e.aliases, []) THEN coalesce(e.aliases, []) + $alias
                ELSE e.aliases END
            """,
            name=canonical,
            alias=entity.name,
        )
        match = f"MATCH (e:{entity.type} {{canonical_name: $name}})"
        params = {"name": canonical}

    if entity.type in MENTIONABLE:
        await tx.run(
            f"""
            {match}
            MATCH (sig:Signal {{signal_id: $signal_id}})
            MERGE (sig)-[:MENTIONS]->(e)
            """,
            signal_id=signal_id,
            **params,
        )


async def _write_relation(tx, relation, graph: _Graph) -> None:  # type: ignore[no-untyped-def]
    from_entity = graph.entities.get(relation.from_)
    to_entity = graph.entities.get(relation.to)
    if from_entity is None or to_entity is None:
        log.warning(
            "relation_endpoint_missing", type=relation.type, from_=relation.from_, to=relation.to
        )
        return

    expected_from, expected_to = RELATION_ENDPOINTS[relation.type]
    if from_entity.type != expected_from or (
        expected_to is not None and to_entity.type != expected_to
    ):
        log.warning(
            "relation_type_mismatch", type=relation.type, from_=relation.from_, to=relation.to
        )
        return

    def clause(side: str, entity: ExtractedEntity) -> tuple[str, dict[str, str]]:
        canonical = graph.canonical[entity.name]
        if entity.type == "Product":
            return (
                f"({side}:Product {{canonical_name: ${side}_name, owner: ${side}_owner}})",
                {f"{side}_name": canonical, f"{side}_owner": graph.product_owner(entity.name)},
            )
        if entity.type == "Segment":
            return f"({side}:Segment {{name: ${side}_name}})", {f"{side}_name": canonical}
        if entity.type == "NumericFact":
            return (
                f"({side}:NumericFact {{uuid: ${side}_name}})",
                {f"{side}_name": graph.fact_ids[entity.name]},
            )
        return (
            f"({side}:{entity.type} {{canonical_name: ${side}_name}})",
            {f"{side}_name": canonical},
        )

    from_clause, from_params = clause("a", from_entity)
    to_clause, to_params = clause("b", to_entity)
    await tx.run(
        f"MATCH {from_clause}, {to_clause} MERGE (a)-[:{relation.type}]->(b)",
        **from_params,
        **to_params,
    )
