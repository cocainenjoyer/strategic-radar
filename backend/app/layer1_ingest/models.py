"""DTO Слоя 1: конфиг источника и стандартный документ (docs/SOURCES.md)."""

import hashlib
from datetime import UTC, date, datetime
from typing import Any

from pydantic import BaseModel, Field


def url_sha256(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


class SourceConfig(BaseModel):
    id: str
    name: str
    url: str
    source_type: str
    credibility: float
    parser: str
    fetch_interval_minutes: int
    enabled: bool = True
    parser_config: dict[str, Any] = Field(default_factory=dict)


class RawDocument(BaseModel):
    source_id: str
    source_type: str
    url: str
    url_hash: str = ""
    title: str
    raw_text: str
    date_published: date | None = None
    date_fetched: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def model_post_init(self, __context: Any) -> None:
        if not self.url_hash:
            self.url_hash = url_sha256(self.url)
