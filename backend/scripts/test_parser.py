"""Ручная проверка парсера: тянет источник и печатает документы.

Запуск из backend/: python -m scripts.test_parser --source-id frank_media [--limit 5] [--save]
"""

import argparse
import asyncio

import structlog

from app.layer1_ingest import repository
from app.layer1_ingest.parsers import html_press_center, rss
from app.layer1_ingest.sources import load_sources
from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()

PARSERS = {
    "rss": rss.fetch_recent,
    "html_press_center": html_press_center.fetch_recent,
}


async def main() -> None:
    parser = argparse.ArgumentParser(description="Прогон одного парсера")
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--save", action="store_true", help="сохранить в raw_documents")
    args = parser.parse_args()

    sources = {s.id: s for s in load_sources(only_enabled=False)}
    if args.source_id not in sources:
        raise SystemExit(f"Нет источника {args.source_id} в sources.yaml")
    source = sources[args.source_id]
    if source.parser not in PARSERS:
        raise SystemExit(f"Парсер {source.parser} ещё не реализован")

    documents = await PARSERS[source.parser](source)
    for doc in documents[: args.limit]:
        print(f"[{doc.date_published}] {doc.title}")
        print(f"  {doc.url}")
        print(f"  {doc.raw_text[:200].replace(chr(10), ' ')}\n")
    log.info("fetched", source_id=source.id, documents=len(documents))

    if args.save:
        new = await repository.save_documents(documents)
        log.info("saved", new=new)
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
