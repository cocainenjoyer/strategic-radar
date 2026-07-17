import json
from datetime import date

from app.layer4_analytics.tactical_scorer import PortfolioAnalysis, ScoredThreat
from app.layer5_recommend.recommender import (
    Recommendation,
    build_prompt,
    generate_recommendation,
    template_recommendation,
)


def _threat(net_effect: float) -> ScoredThreat:
    return ScoredThreat(
        signal_id="sig-1",
        signal_type="rate_change",
        signal_date=date(2026, 7, 6),
        raw_snippet="Т-Банк повысил ставку до 18%",
        source_url="https://frankmedia.ru/1",
        competitor="Т-Банк",
        competitor_product="накопительный счёт",
        competitor_value=18.0,
        our_product="накопительный счёт",
        our_value=14.0,
        polarity="higher_is_threat",
        goal_id=200,
        goal_name="Увеличить портфель вкладов",
        goal_level="B-1",
        impact=0.8,
        freshness=1.0,
        credibility=0.8,
        proximity=0.625,
        score=0.805,
        passed_threshold=True,
        stale=False,
        portfolio=PortfolioAnalysis(
            substitutes=["срочный вклад"],
            net_effect=net_effect,
            verdict="тест",
        ),
    )


def test_template_direct_reaction_when_net_positive() -> None:
    rec = template_recommendation(_threat(net_effect=0.8))
    direct = next(v for v in rec.variants if v.label == "Прямая ценовая реакция")
    assert direct.is_recommended


def test_template_non_price_when_cannibalization() -> None:
    rec = template_recommendation(_threat(net_effect=-0.5))
    direct = next(v for v in rec.variants if v.label == "Прямая ценовая реакция")
    non_price = next(v for v in rec.variants if v.label == "Неценовое удержание")
    assert not direct.is_recommended
    assert non_price.is_recommended
    assert "срочный вклад" in direct.cons


def test_build_prompt_substitutes_all_placeholders() -> None:
    prompt = build_prompt(_threat(0.8))
    assert "{{" not in prompt
    assert "Т-Банк" in prompt
    assert "0.805" in prompt


async def test_generate_with_llm_valid_json() -> None:
    payload = {
        "headline": "Угроза притоку пассивов",
        "variants": [
            {
                "label": "Вариант",
                "description": "Описание",
                "pros": "Плюс",
                "cons": "Минус",
                "is_recommended": True,
            }
        ],
    }

    class FakeLLM:
        async def chat(
            self,
            prompt: str,
            temperature: float = 0.1,
            operation: str = "chat",
            correlation_id: str | None = None,
        ) -> str:
            return json.dumps(payload, ensure_ascii=False)

    rec = await generate_recommendation(_threat(0.8), FakeLLM())
    assert isinstance(rec, Recommendation)
    assert rec.headline == "Угроза притоку пассивов"


async def test_generate_falls_back_to_template_on_garbage() -> None:
    class BrokenLLM:
        async def chat(
            self,
            prompt: str,
            temperature: float = 0.1,
            operation: str = "chat",
            correlation_id: str | None = None,
        ) -> str:
            return "не json"

    rec = await generate_recommendation(_threat(0.8), BrokenLLM())
    assert len(rec.variants) == 3  # шаблон
