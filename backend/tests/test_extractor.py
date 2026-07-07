import json
from datetime import date

import pytest

from app.layer1_ingest.models import RawDocument
from app.layer2_extract.extractor import ExtractionError, build_prompt, extract

DOCUMENT = RawDocument(
    source_id="frank_media",
    source_type="industry_media",
    url="https://frankmedia.ru/test",
    title="Т-Банк повысил ставку",
    raw_text="Т-Банк объявил о повышении ставки по накопительному счёту до 18% годовых.",
    date_published=date(2026, 7, 6),
)

VALID_RESPONSE = json.dumps(
    {
        "signal": {
            "type": "rate_change",
            "date": "2026-07-06",
            "sentiment": "aggressive_move",
            "themes": ["deposit_rates_competition"],
            "raw_snippet": "Т-Банк повысил ставку по накопительному счёту до 18%",
        },
        "entities": [
            {"type": "Competitor", "name": "Т-Банк", "attributes": {}},
            {"type": "Product", "name": "накопительный счёт", "attributes": {}},
            {
                "type": "NumericFact",
                "name": "ставка 18%",
                "attributes": {"value": 18.0, "unit": "%", "kind": "rate"},
            },
        ],
        "relations": [
            {"from": "Т-Банк", "type": "LAUNCHED", "to": "накопительный счёт"},
            {"from": "накопительный счёт", "type": "HAS_RATE", "to": "ставка 18%"},
        ],
    },
    ensure_ascii=False,
)


class FakeLLM:
    def __init__(self, responses: list[str]) -> None:
        self._responses = responses
        self.calls: list[str] = []
        self.operations: list[str] = []

    async def chat(
        self,
        prompt: str,
        temperature: float = 0.1,
        operation: str = "chat",
        correlation_id: str | None = None,
    ) -> str:
        self.calls.append(prompt)
        self.operations.append(operation)
        return self._responses[len(self.calls) - 1]


def test_build_prompt_substitutes_placeholders() -> None:
    prompt = build_prompt(DOCUMENT)
    assert "{{DOCUMENT_TEXT}}" not in prompt
    assert "{{THEMES_LIST}}" not in prompt
    assert "deposit_rates_competition" in prompt
    assert "Т-Банк объявил о повышении" in prompt


async def test_extract_valid_first_try() -> None:
    llm = FakeLLM([VALID_RESPONSE])
    result = await extract(DOCUMENT, llm)
    assert result.signal.type == "rate_change"
    assert len(result.entities) == 3
    assert result.relations[0].from_ == "Т-Банк"
    assert len(llm.calls) == 1


async def test_extract_handles_json_in_code_fence() -> None:
    llm = FakeLLM([f"```json\n{VALID_RESPONSE}\n```"])
    result = await extract(DOCUMENT, llm)
    assert result.signal.sentiment == "aggressive_move"


async def test_extract_retries_on_invalid_json() -> None:
    llm = FakeLLM(["это не json", VALID_RESPONSE])
    result = await extract(DOCUMENT, llm)
    assert result.signal.type == "rate_change"
    assert len(llm.calls) == 2
    assert "Ошибка предыдущей попытки" in llm.calls[1]


async def test_extract_fails_after_retries() -> None:
    llm = FakeLLM(["мусор", "{\"signal\": {}}", "{}"])
    with pytest.raises(ExtractionError):
        await extract(DOCUMENT, llm)
    assert len(llm.calls) == 3
