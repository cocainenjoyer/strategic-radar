"""DTO результата LLM-извлечения (T2.5). Схема — data/seed/prompts/extract.md."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

EntityType = Literal["Competitor", "Product", "Segment", "NumericFact", "Regulator", "Person"]
RelationType = Literal[
    "LAUNCHED", "HAS_RATE", "TARGETS", "REGULATES", "PARTNERED_WITH", "LED_BY"
]
SignalType = Literal[
    "product_launch",
    "rate_change",
    "regulatory",
    "m_and_a",
    "personnel",
    "partnership",
    "strategy_announcement",
    "financial_results",
    "other",
]
Sentiment = Literal["aggressive_move", "defensive_move", "neutral", "opportunity"]


class SignalInfo(BaseModel):
    type: SignalType
    date: date
    sentiment: Sentiment
    themes: list[str] = Field(default_factory=list, max_length=2)
    raw_snippet: str


class ExtractedEntity(BaseModel):
    type: EntityType
    name: str
    attributes: dict[str, Any] = Field(default_factory=dict)


class ExtractedRelation(BaseModel):
    from_: str = Field(alias="from")
    type: RelationType
    to: str


class ExtractionResult(BaseModel):
    signal: SignalInfo
    entities: list[ExtractedEntity]
    relations: list[ExtractedRelation] = Field(default_factory=list)
