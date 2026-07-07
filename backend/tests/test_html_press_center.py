from app.layer1_ingest.models import SourceConfig
from app.layer1_ingest.parsers.html_press_center import (
    extract_article_links,
    parse_article,
)

SOURCE = SourceConfig(
    id="tbank_press",
    name="Т-Банк — пресс-центр",
    url="https://www.tbank.ru/about/news/",
    source_type="official_press",
    credibility=1.0,
    parser="html_press_center",
    fetch_interval_minutes=30,
    parser_config={
        "list_selector": "article.news-item",
        "link_selector": "a.news-item__link",
        "title_selector": "h1",
        "body_selector": "div.article-body",
        "date_selector": "time",
        "date_format": "%d.%m.%Y",
    },
)

LIST_HTML = """
<html><body>
  <article class="news-item">
    <a class="news-item__link" href="/about/news/100/">Новость раз</a>
  </article>
  <article class="news-item">
    <a class="news-item__link" href="https://www.tbank.ru/about/news/200/">Новость два</a>
  </article>
  <article class="news-item"><span>без ссылки</span></article>
  <article class="news-item">
    <a class="news-item__link" href="/about/news/100/">дубль первой</a>
  </article>
</body></html>
"""

ARTICLE_HTML = """
<html><body>
  <nav>меню, которое надо вырезать</nav>
  <h1>Т-Банк запустил вклад со ставкой 19%</h1>
  <time datetime="">02.07.2026</time>
  <div class="article-body">
    <p>Т-Банк объявил о запуске вклада со ставкой 19% годовых.</p>
    <script>console.log('мусор')</script>
    <p>Предложение действует до конца лета.</p>
  </div>
  <footer>подвал</footer>
</body></html>
"""


def test_extract_links_resolves_and_dedupes() -> None:
    links = extract_article_links(LIST_HTML, SOURCE.url, SOURCE.parser_config)
    assert links == [
        "https://www.tbank.ru/about/news/100/",
        "https://www.tbank.ru/about/news/200/",
    ]


def test_parse_article_full() -> None:
    doc = parse_article(SOURCE, "https://www.tbank.ru/about/news/100/", ARTICLE_HTML)
    assert doc is not None
    assert doc.title == "Т-Банк запустил вклад со ставкой 19%"
    assert "19% годовых" in doc.raw_text
    assert "console.log" not in doc.raw_text
    assert "меню" not in doc.raw_text
    assert doc.date_published is not None
    assert doc.date_published.isoformat() == "2026-07-02"
    assert doc.source_id == "tbank_press"


def test_parse_article_returns_none_when_selectors_fail() -> None:
    assert parse_article(SOURCE, "https://x/1", "<html><body>пусто</body></html>") is None
