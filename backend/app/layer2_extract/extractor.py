"""Извлечение сущностей из документа через LLM (T2.5).

Промпт загружается из data/seed/prompts/extract.md при каждом вызове —
можно менять без деплоя. Выход валидируется Pydantic; при невалидном
JSON — повторный запрос с текстом ошибки (max 2 ретрая, docs/PROMPTS.md).
"""

import hashlib
import json
import re
from pathlib import Path

import structlog
import yaml

from app.layer1_ingest.models import RawDocument
from app.layer2_extract.gigachat_client import LLMClient
from app.layer2_extract.models import ExtractionResult

log = structlog.get_logger()

SEED_DIR = Path(__file__).parents[3] / "data" / "seed"
PROMPT_FILE = SEED_DIR / "prompts" / "extract.md"
THEMES_FILE = SEED_DIR / "themes.yaml"

VALIDATION_RETRIES = 2
EXTRACT_TEMPERATURE = 0.1

# Значимый сигнал пресс-релиза/новости почти всегда в первых абзацах.
# Обрезаем длинный хвост, чтобы ограничить расход токенов на извлечение:
# 8000 символов ≈ 2.6к токенов на текст документа (см. usage.CHARS_PER_TOKEN).
MAX_RAW_TEXT_CHARS = 8000


class ExtractionError(Exception):
    """Ответ LLM так и не прошёл валидацию после всех ретраев."""


def extractor_version() -> str:
    """Версия промпта извлечения (A1) — короткий хеш содержимого extract.md.
    Меняется при любой правке промпта, пишется на Signal для трассируемости:
    каким промптом извлечён конкретный сигнал."""
    return hashlib.sha256(PROMPT_FILE.read_bytes()).hexdigest()[:12]


def _themes_list() -> str:
    with THEMES_FILE.open() as f:
        themes = yaml.safe_load(f)["themes"]
    return "\n".join(f"- {t['slug']} — {t['name']}" for t in themes)


def build_prompt(document: RawDocument) -> str:
    raw_text = document.raw_text
    if len(raw_text) > MAX_RAW_TEXT_CHARS:
        log.info(
            "raw_text_truncated",
            url=document.url,
            original_chars=len(raw_text),
            kept_chars=MAX_RAW_TEXT_CHARS,
        )
        raw_text = raw_text[:MAX_RAW_TEXT_CHARS]
    template = PROMPT_FILE.read_text()
    return (
        template.replace("{{THEMES_LIST}}", _themes_list())
        .replace("{{DOCUMENT_DATE}}", str(document.date_published or "неизвестна"))
        .replace("{{DOCUMENT_SOURCE}}", document.source_id)
        .replace("{{DOCUMENT_TEXT}}", f"{document.title}\n\n{raw_text}")
    )


def _strip_json(text: str) -> str:
    """LLM иногда заворачивает JSON в ```-блок — вырезаем."""
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if match:
        return match.group(1)
    return text.strip()


def parse_extraction(text: str) -> ExtractionResult:
    return ExtractionResult.model_validate(json.loads(_strip_json(text)))


async def extract(document: RawDocument, llm: LLMClient) -> ExtractionResult:
    prompt = build_prompt(document)
    last_error = ""
    for attempt in range(1 + VALIDATION_RETRIES):
        if attempt == 0:
            current_prompt = prompt
        else:
            current_prompt = (
                f"{prompt}\n\n## Ошибка предыдущей попытки\n\n"
                f"Твой прошлый ответ не прошёл валидацию: {last_error}\n"
                "Исправь и верни строго JSON по схеме."
            )
        response = await llm.chat(
            current_prompt,
            temperature=EXTRACT_TEMPERATURE,
            operation="extract",
            correlation_id=document.url,
        )
        try:
            result = parse_extraction(response)
            log.info(
                "extraction_ok",
                url=document.url,
                entities=len(result.entities),
                relations=len(result.relations),
                signal_type=result.signal.type,
                attempt=attempt + 1,
            )
            return result
        except Exception as exc:
            last_error = str(exc)[:500]
            log.warning("extraction_invalid", url=document.url, attempt=attempt + 1)
    raise ExtractionError(f"Невалидный ответ LLM после ретраев: {last_error}")
