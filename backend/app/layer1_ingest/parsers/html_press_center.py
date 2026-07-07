"""Парсер пресс-центров банков через CSS-селекторы (docs/SOURCES.md).

Селекторы задаются в parser_config источника (sources.yaml):
list_selector, link_selector, title_selector, body_selector,
date_selector, date_format. Разбор отделён от скачивания —
extract_article_links() и parse_article() тестируются на фикстурах.

Внимание: tbank.ru и alfabank.ru обрывают TLS-хендшейк для не-браузерных
клиентов (проверено 2026-07-07) — для них нужен обход (headless-браузер
или прокси), источники выключены в sources.yaml.
"""

import asyncio
from datetime import date, datetime
from urllib.parse import urljoin

import httpx
import structlog
from bs4 import BeautifulSoup

from app.layer1_ingest.models import RawDocument, SourceConfig
from app.layer1_ingest.parsers.rss import REQUEST_HEADERS

log = structlog.get_logger()

REQUEST_TIMEOUT_SEC = 30
MAX_RETRIES = 2
MAX_ARTICLES_PER_FETCH = 20

_STRIP_TAGS = ["script", "style", "nav", "header", "footer", "aside", "form"]


def extract_article_links(list_html: str, base_url: str, config: dict) -> list[str]:  # type: ignore[type-arg]
    """Ссылки на статьи со страницы списка: list_selector → link_selector."""
    soup = BeautifulSoup(list_html, "html.parser")
    links: list[str] = []
    for item in soup.select(config["list_selector"]):
        anchor = item.select_one(config.get("link_selector", "a"))
        if anchor is None and item.name == "a":
            anchor = item
        href = anchor.get("href") if anchor else None
        if not href:
            continue
        url = urljoin(base_url, str(href))
        if url not in links:
            links.append(url)
    return links


def _parse_date(raw: str, date_format: str | None) -> date | None:
    raw = raw.strip()
    if date_format:
        try:
            return datetime.strptime(raw, date_format).date()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError:
        return None


def parse_article(
    source: SourceConfig, url: str, article_html: str
) -> RawDocument | None:
    """Одна страница статьи → RawDocument. None, если селекторы не сработали."""
    config = source.parser_config
    soup = BeautifulSoup(article_html, "html.parser")
    for tag in soup(_STRIP_TAGS):
        tag.decompose()

    title_node = soup.select_one(config.get("title_selector", "h1"))
    body_node = soup.select_one(config.get("body_selector", "article"))
    if title_node is None or body_node is None:
        log.warning("article_selectors_failed", source_id=source.id, url=url)
        return None

    published = None
    date_node = soup.select_one(config.get("date_selector", "time"))
    if date_node is not None:
        raw_date = str(date_node.get("datetime") or date_node.get_text(strip=True))
        published = _parse_date(raw_date, config.get("date_format"))

    return RawDocument(
        source_id=source.id,
        source_type=source.source_type,
        url=url,
        title=title_node.get_text(strip=True),
        raw_text=body_node.get_text(separator="\n", strip=True),
        date_published=published,
    )


async def _get(client: httpx.AsyncClient, url: str) -> str:
    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 2):
        try:
            response = await client.get(url)
            response.raise_for_status()
            return response.text
        except Exception as exc:  # noqa: BLE001 — retry и наверх
            last_error = exc
            if attempt <= MAX_RETRIES:
                await asyncio.sleep(2**attempt)
    raise RuntimeError(f"{url} недоступен: {last_error}")


async def fetch_recent(source: SourceConfig) -> list[RawDocument]:
    async with httpx.AsyncClient(
        timeout=REQUEST_TIMEOUT_SEC, follow_redirects=True, headers=REQUEST_HEADERS
    ) as client:
        list_html = await _get(client, source.url)
        links = extract_article_links(list_html, source.url, source.parser_config)
        documents = []
        for url in links[:MAX_ARTICLES_PER_FETCH]:
            try:
                article_html = await _get(client, url)
            except RuntimeError as exc:
                log.warning("article_fetch_failed", source_id=source.id, error=str(exc))
                continue
            document = parse_article(source, url, article_html)
            if document is not None:
                documents.append(document)
    log.info("press_center_fetched", source_id=source.id, documents=len(documents))
    return documents
