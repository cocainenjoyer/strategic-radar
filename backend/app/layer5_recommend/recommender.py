"""Генерация тактической рекомендации (T2.9, Слой 5).

Контекст собирается из графа (ScoredThreat), не из сырого текста.
С LLM — промпт data/seed/prompts/recommend.md; без LLM — шаблонный
fallback (осознанное упрощение, docs/ROADMAP.md «что можно вырезать»).
"""

import json
import re
from pathlib import Path

import structlog
from pydantic import BaseModel, Field

from app.layer2_extract.gigachat_client import LLMClient
from app.layer2_extract.usage import BudgetExceededError
from app.layer4_analytics.tactical_scorer import ScoredThreat

log = structlog.get_logger()

PROMPT_FILE = Path(__file__).parents[3] / "data" / "seed" / "prompts" / "recommend.md"
RECOMMEND_TEMPERATURE = 0.3
VALIDATION_RETRIES = 2


class Variant(BaseModel):
    label: str
    description: str
    pros: str
    cons: str
    is_recommended: bool = False


class Recommendation(BaseModel):
    headline: str
    variants: list[Variant] = Field(min_length=1)


def build_prompt(threat: ScoredThreat) -> str:
    facts = f"{threat.raw_snippet}. Тип сигнала: {threat.signal_type}, дата: {threat.signal_date}"
    # Конкурентный сценарий — упомянуть конкурента; регуляторный (Часть B) —
    # регулятора. threat.competitor теперь Optional (гибкий обход, A часть) —
    # печатать "конкурент: None" для регуляторного сценария было бы фактически
    # неверно и могло бы сбить модель с толку.
    if threat.competitor is not None:
        facts += f", конкурент: {threat.competitor}"
    elif threat.regulator is not None:
        facts += f", регулятор: {threat.regulator}"
    if threat.competitor_value is not None:
        facts += f", значение метрики конкурента: {threat.competitor_value}"
    our = threat.our_product
    if threat.our_value is not None:
        facts_our = f"{our}, наше значение: {threat.our_value}, полярность: {threat.polarity}"
    else:
        facts_our = our
    portfolio = threat.portfolio.verdict if threat.portfolio else "портфельный анализ недоступен"
    return (
        PROMPT_FILE.read_text()
        .replace("{{SIGNAL_FACTS}}", facts)
        .replace("{{AFFECTED_GOAL}}", f"{threat.goal_name} (уровень {threat.goal_level})")
        .replace("{{OUR_PRODUCT}}", facts_our)
        .replace("{{IMPACT}}", str(threat.impact))
        .replace("{{FRESHNESS}}", str(threat.freshness))
        .replace("{{CREDIBILITY}}", str(threat.credibility))
        .replace("{{PROXIMITY}}", str(threat.proximity))
        .replace("{{TOTAL_SCORE}}", str(threat.score))
        .replace("{{PORTFOLIO_ANALYSIS}}", portfolio)
        .replace("{{IMPACT_NATURE}}", threat.impact_nature or "—")
    )


def _strip_json(text: str) -> str:
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    return match.group(1) if match else text.strip()


def template_recommendation(threat: ScoredThreat) -> Recommendation:
    """Детерминированный fallback без LLM."""
    if threat.impact_nature == "opportunity":
        return _template_opportunity(threat)

    # Угроза (конкурентный сценарий или регуляторная угроза, Часть B) —
    # actor может быть конкурентом ИЛИ регулятором, threat.competitor теперь
    # Optional (A часть, гибкий обход).
    actor = threat.competitor or threat.regulator or "Событие"
    direct_ok = threat.portfolio is None or threat.portfolio.net_effect >= 0
    cannibalized = (
        ", ".join(threat.portfolio.substitutes)
        if threat.portfolio and threat.portfolio.substitutes
        else None
    )
    headline = f"{actor}: {threat.raw_snippet} — затронута цель «{threat.goal_name}»"
    variants = [
        Variant(
            label="Прямая ценовая реакция",
            description=f"Симметрично улучшить условия по продукту «{threat.our_product}».",
            pros="Быстро закрывает разрыв с конкурентом.",
            cons=(
                f"Каннибализирует {cannibalized}."
                if cannibalized and not direct_ok
                else "Снижает маржу продукта."
            ),
            is_recommended=direct_ok,
        ),
        Variant(
            label="Неценовое удержание",
            description="Усилить неценовые условия: лимиты, бонусы, сервисные преимущества.",
            pros="Не трогает маржу и не каннибализирует смежные продукты.",
            cons="Эффект медленнее и слабее прямой ценовой реакции.",
            is_recommended=not direct_ok,
        ),
        Variant(
            label="Наблюдение без реакции",
            description="Зафиксировать событие, отслеживать динамику притока 2-4 недели.",
            pros="Нулевая стоимость, нет риска избыточной реакции.",
            cons="Риск потери клиентов, если движение конкурента сработает.",
            is_recommended=False,
        ),
    ]
    return Recommendation(headline=headline, variants=variants)


def _template_opportunity(threat: ScoredThreat) -> Recommendation:
    """Fallback для impact_nature=opportunity (Часть B, регуляторный
    сценарий) — варианты про использование момента, не защиту от угрозы,
    которой в этом случае нет."""
    actor = threat.regulator or threat.competitor or "Событие"
    headline = f"{actor}: {threat.raw_snippet} — возможность для цели «{threat.goal_name}»"
    variants = [
        Variant(
            label="Использовать изменившиеся условия",
            description=f"Скорректировать условия по продукту «{threat.our_product}» "
            "в свою пользу, пока рыночная конъюнктура благоприятна.",
            pros="Прямая выгода от макроусловий без давления со стороны конкурентов.",
            cons="Окно возможности может закрыться при следующем изменении показателя.",
            is_recommended=True,
        ),
        Variant(
            label="Наблюдение без реакции",
            description="Зафиксировать событие, оценить масштаб возможности за 2-4 недели.",
            pros="Нулевая стоимость, нет риска поспешного решения.",
            cons="Риск упустить момент, если окно возможности узкое.",
            is_recommended=False,
        ),
    ]
    return Recommendation(headline=headline, variants=variants)


async def generate_recommendation(
    threat: ScoredThreat, llm: LLMClient | None = None
) -> Recommendation:
    if llm is None:
        log.info("recommendation_template_fallback", signal_id=threat.signal_id)
        return template_recommendation(threat)

    prompt = build_prompt(threat)
    last_error = ""
    for attempt in range(1 + VALIDATION_RETRIES):
        current = prompt if attempt == 0 else (
            f"{prompt}\n\n## Ошибка предыдущей попытки\n\n{last_error}\n"
            "Исправь и верни строго JSON по схеме."
        )
        try:
            response = await llm.chat(
                current,
                temperature=RECOMMEND_TEMPERATURE,
                operation="recommend",
                correlation_id=threat.signal_id,
            )
        except BudgetExceededError:
            log.warning("recommendation_budget_exceeded_using_template",
                        signal_id=threat.signal_id)
            return template_recommendation(threat)
        try:
            return Recommendation.model_validate(json.loads(_strip_json(response)))
        except Exception as exc:
            last_error = str(exc)[:500]
            log.warning("recommendation_invalid", attempt=attempt + 1)
    log.error("recommendation_llm_failed_using_template", signal_id=threat.signal_id)
    return template_recommendation(threat)
