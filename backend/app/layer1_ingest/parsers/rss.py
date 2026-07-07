"""Универсальный RSS/Atom-парсер (docs/SOURCES.md).

Работает с любым источником, у которого parser: rss в sources.yaml.
Скачивание отделено от разбора: parse_feed() — чистая функция,
тестируется на фикстурах без сети.
"""

import asyncio
from datetime import date

import feedparser
import httpx
import structlog
from bs4 import BeautifulSoup

from app.layer1_ingest.models import RawDocument, SourceConfig

log = structlog.get_logger()

REQUEST_TIMEOUT_SEC = 30
MAX_RETRIES = 2

# Без браузерных заголовков часть источников (ЦБ) отдаёт пустой ответ
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}


def _entry_date(entry: feedparser.FeedParserDict) -> date | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed is None:
        return None
    return date(parsed.tm_year, parsed.tm_mon, parsed.tm_mday)


def _entry_text(entry: feedparser.FeedParserDict) -> str:
    # content полнее, чем summary — берём максимум доступного
    if entry.get("content"):
        html = entry["content"][0].get("value", "")
    else:
        html = entry.get("summary", "")
    soup = BeautifulSoup(html, "html.parser")
    return soup.get_text(separator="\n", strip=True)


def parse_feed(source: SourceConfig, content: bytes) -> list[RawDocument]:
    feed = feedparser.parse(content)
    documents = []
    for entry in feed.entries:
        link = entry.get("link")
        title = entry.get("title", "").strip()
        if not link or not title:
            continue
        documents.append(
            RawDocument(
                source_id=source.id,
                source_type=source.source_type,
                url=link,
                title=title,
                raw_text=_entry_text(entry),
                date_published=_entry_date(entry),
            )
        )
    return documents


async def fetch_recent(source: SourceConfig) -> list[RawDocument]:
    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 2):
        try:
            async with httpx.AsyncClient(
                timeout=REQUEST_TIMEOUT_SEC, follow_redirects=True, headers=REQUEST_HEADERS
            ) as client:
                response = await client.get(source.url)
                response.raise_for_status()
            documents = parse_feed(source, response.content)
            log.info("rss_fetched", source_id=source.id, documents=len(documents))
            return documents
        except Exception as exc:  # noqa: BLE001 — один источник не роняет пайплайн
            last_error = exc
            if attempt <= MAX_RETRIES:
                delay = 2**attempt
                log.warning(
                    "rss_fetch_retry", source_id=source.id, attempt=attempt, delay=delay
                )
                await asyncio.sleep(delay)
    log.error("rss_fetch_failed", source_id=source.id, error=str(last_error))
    raise RuntimeError(f"Источник {source.id} недоступен: {last_error}")
