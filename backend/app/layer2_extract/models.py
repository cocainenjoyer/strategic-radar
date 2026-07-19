"""DTO результата LLM-извлечения (T2.5). Схема — data/seed/prompts/extract.md."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

EntityType = Literal["Competitor", "Product", "Segment", "NumericFact", "Regulator", "Person"]
RelationType = Literal[
    "LAUNCHED", "HAS_RATE", "TARGETS", "REGULATES", "PARTNERED_WITH", "LED_BY", "SET_RATE"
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

# Порог уверенности темы (T3.15): ниже — сигнал считается неклассифицированным
# (theme_status='unclassified'), без ребра BELONGS_TO_THEME, в корзину discovery.
THEME_CONFIDENCE_THRESHOLD = 0.5


class ThemeGuess(BaseModel):
    """Тема, предложенная LLM, с уверенностью (STRATEGIC_V2.md §1)."""

    slug: str
    confidence: float = 1.0


class SignalInfo(BaseModel):
    type: SignalType
    date: date
    sentiment: Sentiment
    themes: list[ThemeGuess] = Field(default_factory=list, max_length=2)
    raw_snippet: str

    @field_validator("themes", mode="before")
    @classmethod
    def _coerce_themes(cls, value: Any) -> Any:
        """Обратная совместимость: старый формат ["slug"] → confidence=1.0."""
        if isinstance(value, list):
            return [
                {"slug": item, "confidence": 1.0} if isinstance(item, str) else item
                for item in value
            ]
        return value

    @property
    def max_confidence(self) -> float:
        return max((t.confidence for t in self.themes), default=0.0)

    def confident_slugs(
        self, threshold: float = THEME_CONFIDENCE_THRESHOLD
    ) -> list[str]:
        """Слаги тем с уверенностью не ниже порога (для BELONGS_TO_THEME)."""
        return [t.slug for t in self.themes if t.confidence >= threshold]

    def confident_themes(
        self, threshold: float = THEME_CONFIDENCE_THRESHOLD
    ) -> list[ThemeGuess]:
        """Темы с уверенностью не ниже порога, с самой confidence (не только slug) —
        пишется на ребро BELONGS_TO_THEME, а не только как максимум на сигнале."""
        return [t for t in self.themes if t.confidence >= threshold]

    @property
    def is_classified(self) -> bool:
        return self.max_confidence >= THEME_CONFIDENCE_THRESHOLD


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
