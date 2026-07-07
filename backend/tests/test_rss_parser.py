from datetime import date
from pathlib import Path

from app.layer1_ingest.models import SourceConfig, url_sha256
from app.layer1_ingest.parsers.rss import parse_feed

FIXTURE = Path(__file__).parent / "fixtures" / "frank_media.rss"

SOURCE = SourceConfig(
    id="frank_media",
    name="Frank Media",
    url="https://frankrg.com/feed",
    source_type="industry_media",
    credibility=0.8,
    parser="rss",
    fetch_interval_minutes=120,
)


def test_parse_feed_returns_documents() -> None:
    docs = parse_feed(SOURCE, FIXTURE.read_bytes())

    assert len(docs) == 2  # запись без link пропущена
    first = docs[0]
    assert first.source_id == "frank_media"
    assert first.source_type == "industry_media"
    assert first.url == "https://frankrg.com/12345"
    assert first.title == "Т-Банк повысил ставку по накопительному счёту до 18%"
    assert first.date_published == date(2026, 7, 6)
    assert first.url_hash == url_sha256(first.url)


def test_parse_feed_strips_html() -> None:
    docs = parse_feed(SOURCE, FIXTURE.read_bytes())
    text = docs[0].raw_text
    assert "18% годовых" in text
    assert "<p>" not in text and "<b>" not in text
