# Источники: whitelist для банковского ритейла

Полный список источников для MVP + инструкции по парсерам. Живёт в `data/seed/sources.yaml`.

Принцип: **10 источников достаточно для MVP**. Расширение — это следующие итерации.

---

## Whitelist

```yaml
sources:
  # ============ ПРЕСС-РЕЛИЗЫ КОНКУРЕНТОВ ============

  - id: tbank_press
    name: Т-Банк — пресс-центр
    url: https://www.tbank.ru/about/news/
    source_type: official_press
    credibility: 1.0
    parser: html_press_center
    fetch_interval_minutes: 30
    parser_config:
      list_selector: "article.news-item"
      link_selector: "a.news-item__link"
      title_selector: "h1"
      body_selector: "div.article-body"
      date_selector: "time"
      date_format: "%d.%m.%Y"

  - id: alfabank_press
    name: Альфа-Банк — новости
    url: https://alfabank.ru/press/news/
    source_type: official_press
    credibility: 1.0
    parser: html_press_center
    fetch_interval_minutes: 30

  - id: vtb_press
    name: ВТБ — пресс-центр
    url: https://www.vtb.ru/o-banke/press-tsentr/
    source_type: official_press
    credibility: 1.0
    parser: html_press_center
    fetch_interval_minutes: 30

  # ============ РЕГУЛЯТОР ============

  - id: cbr_press
    name: ЦБ РФ — пресс-релизы
    url: https://www.cbr.ru/press/event/
    source_type: regulator_press
    credibility: 1.0
    parser: html_press_center
    fetch_interval_minutes: 60

  # ============ ОТРАСЛЕВЫЕ СМИ ============

  - id: frank_media
    name: Frank Media
    # Обновлено 2026-07-07: сайт переехал, старый url https://frankrg.com/feed отдаёт 404
    url: https://frankmedia.ru/feed
    source_type: industry_media
    credibility: 0.8
    parser: rss
    fetch_interval_minutes: 120

  - id: banki_ru_news
    name: Banki.ru — новости
    url: https://www.banki.ru/xml/news.rss
    source_type: industry_media
    credibility: 0.7
    parser: rss
    fetch_interval_minutes: 120

  - id: rbc_finance
    name: РБК — Финансы
    url: https://rssexport.rbc.ru/rbcnews/news/30/full.rss
    source_type: business_media
    credibility: 0.7
    parser: rss
    fetch_interval_minutes: 180

  # ============ TELEGRAM ============
  # Вырезано из MVP (решение техлида 2026-07-07). Конфиг оставлен для
  # пост-MVP итераций; в data/seed/sources.yaml источник отсутствует.

  - id: tg_bankomania
    name: Банкомания (Telegram)
    url: https://t.me/bankomania
    source_type: telegram_channel
    credibility: 0.5
    parser: telegram
    fetch_interval_minutes: 60
    parser_config:
      channel_username: "bankomania"

  # ============ ОТЧЁТНОСТИ ============

  - id: sber_investor
    name: Сбер — раздел для инвесторов
    url: https://www.sberbank.com/ru/investor-relations
    source_type: financial_results
    credibility: 1.0
    parser: html_quarterly
    fetch_interval_minutes: 1440   # раз в сутки

  - id: tbank_investor
    name: TCS Group — IR
    url: https://www.tinkoff.ru/eng/ir/
    source_type: financial_results
    credibility: 1.0
    parser: html_quarterly
    fetch_interval_minutes: 1440
```

---

## Типы парсеров

Реализация в `backend/app/layer1_ingest/parsers/`. Каждый парсер — отдельный модуль, реализующий общий интерфейс:

```python
class ParserProtocol(Protocol):
    async def fetch_recent(self, source_config: SourceConfig) -> list[RawDocument]: ...
```

### `rss.py` — универсальный RSS-парсер

Работает с любыми RSS/Atom-лентами. Использует `feedparser`.

```python
import feedparser
from bs4 import BeautifulSoup

async def fetch_recent(source_config):
    feed = feedparser.parse(source_config.url)
    documents = []
    for entry in feed.entries:
        # Очистка HTML в теле
        soup = BeautifulSoup(entry.get('summary', ''), 'html.parser')
        text = soup.get_text(separator='\n', strip=True)

        # Дедупликация по URL-хешу — вызывается снаружи
        doc = RawDocument(
            source_id=source_config.id,
            source_type=source_config.source_type,
            url=entry.link,
            title=entry.title,
            raw_text=text,
            date_published=parse_date(entry.get('published')),
        )
        documents.append(doc)
    return documents
```

### `html_press_center.py` — парсер пресс-центров банков

Работает через CSS-селекторы из `parser_config`. Использует `httpx` + `beautifulsoup4`.

Шаги:
1. GET страницу списка.
2. Извлечь ссылки на статьи через `list_selector` + `link_selector`.
3. Для каждой ссылки — GET страницу статьи.
4. Извлечь заголовок, тело, дату.
5. Очистить тело от «Читайте также», меню, куки-баннеров.

**Важно:** каждый банк меняет вёрстку раз в год-два — парсеры ломаются, надо мониторить.

### `telegram.py` — парсер Telegram-каналов

Через `telethon` (клиентский API) или Telegram Bot API. Второй проще, но не для всех каналов доступен.

Для MVP — `telethon`. Требует `TG_API_ID` и `TG_API_HASH` в env.

```python
from telethon import TelegramClient

async def fetch_recent(source_config):
    client = TelegramClient('session', api_id, api_hash)
    async with client:
        channel = await client.get_entity(source_config.parser_config['channel_username'])
        messages = await client.get_messages(channel, limit=50)
        # ... конвертация в RawDocument
```

### `html_quarterly.py` — парсер разделов для инвесторов

Ищет PDF-отчёты и пресс-релизы к отчётностям. Опрашивается редко (раз в сутки), потому что новые отчёты выходят раз в квартал.

---

## Стандартный `RawDocument`

Формат, в котором все парсеры возвращают документы (Pydantic-модель):

```python
class RawDocument(BaseModel):
    source_id: str            # 'tbank_press'
    source_type: str          # 'official_press'
    url: str
    url_hash: str             # SHA256(url) — для дедупликации
    title: str
    raw_text: str
    date_published: date | None
    date_fetched: datetime
```

Дедупликация — на уровне БД: `UNIQUE (url_hash)` в таблице `raw_documents`. Парсер может возвращать документы, которые уже есть — INSERT просто провалится, ловим исключение.

---

## Обработка ошибок парсеров

Каждый парсер должен быть устойчив: если один упал — не должен ронять весь пайплайн.

- Таймаут запроса: 30 секунд.
- Retry: 2 попытки с exponential backoff.
- Логирование каждой ошибки в `structlog`.
- Если парсер сломался 3 раза подряд — источник помечается как `unhealthy`, отправляется алерт (в MVP — просто лог, в проде — Slack).

Отдельный endpoint для админки:

```
GET /api/admin/sources/health
→ [
    {"id": "tbank_press", "status": "healthy", "last_success": "...", "docs_last_24h": 5},
    {"id": "cbr_press", "status": "unhealthy", "last_error": "...", "failed_at": "..."}
  ]
```

---

## Как расширять список

При добавлении нового источника:

1. Добавить запись в `sources.yaml`.
2. Если тип парсера новый — добавить модуль в `parsers/`.
3. Прогнать вручную: `python -m backend.scripts.test_parser --source-id NEW_ID`.
4. Проверить, что документы корректно записались в `raw_documents`.
5. Проверить извлечение (Слой 2) на паре реальных документов.

**Не добавляй больше 2-3 источников за раз.** Каждый требует калибровки.
