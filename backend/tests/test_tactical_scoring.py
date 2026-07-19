"""Юнит-тесты чистых функций тактического скоринга (docs/SCORING.md)."""

import math
from datetime import date

from app.layer4_analytics.tactical_scorer import (
    PathContext,
    compute_competitive_impact,
    compute_freshness,
    compute_impact,
    compute_proximity,
    compute_regulatory_impact,
    extract_path_context,
    get_macro_sensitivity,
    is_stale,
    macro_sensitivity_config,
    portfolio_effect,
    total_score,
)


def test_impact_higher_is_threat() -> None:
    # Конкурент 18%, мы 14%, разрыв 4 из max_gap 5 → 0.8
    assert compute_competitive_impact(18.0, 14.0, "higher_is_threat", "rate_change") == 0.8


def test_impact_opportunity_is_zero() -> None:
    # Конкурент ниже нас при higher_is_threat — возможность, не угроза
    assert compute_competitive_impact(12.0, 14.0, "higher_is_threat", "rate_change") == 0.0


def test_impact_lower_is_threat() -> None:
    # Кредит: конкурент дешевле на 2.5 → угроза 0.5
    assert compute_competitive_impact(19.5, 22.0, "lower_is_threat", "rate_change") == 0.5


def test_impact_caps_at_one() -> None:
    assert compute_competitive_impact(30.0, 14.0, "higher_is_threat", "rate_change") == 1.0


def test_impact_heuristics_without_values() -> None:
    assert compute_competitive_impact(
        None, None, None, "regulatory", has_related_theme=True
    ) == 0.7
    assert compute_competitive_impact(
        None, None, None, "regulatory", has_related_theme=False
    ) == 0.4
    assert compute_competitive_impact(None, None, None, "m_and_a") == 0.6
    assert compute_competitive_impact(None, None, None, "product_launch") == 0.5
    assert compute_competitive_impact(None, None, None, "strategy_announcement") == 0.45
    assert compute_competitive_impact(None, None, None, "partnership") == 0.35
    assert compute_competitive_impact(None, None, None, "financial_results") == 0.3
    assert compute_competitive_impact(None, None, None, "personnel") == 0.2
    assert compute_competitive_impact(None, None, None, "other") == 0.3  # default, тип вне таблицы


def test_extract_path_context_competitive_scenario() -> None:
    """Путь через конкурента — PathContext заполняет competitor/
    competitor_product/our_product/goal, regulator остаётся None."""
    path_nodes = [
        {"labels": ["Signal"], "props": {"type": "rate_change", "raw_snippet": "тест"}},
        {"labels": ["Competitor"], "props": {"canonical_name": "Т-Банк"}},
        {"labels": ["Product"], "props": {"canonical_name": "вклад конкурента", "owner": "Т-Банк"}},
        {"labels": ["Segment"], "props": {"name": "массовая розница"}},
        {
            "labels": ["Product"],
            "props": {"canonical_name": "наш вклад", "owner": "OwnCompany", "rate": 12.0},
        },
        {"labels": ["Goal"], "props": {"goal_id": 1, "name": "цель", "level": "B-1"}},
    ]
    rel_types = ["MENTIONS", "LAUNCHED", "TARGETS", "TARGETS", "CONTRIBUTES_TO"]
    context = extract_path_context(path_nodes, rel_types)

    assert context.competitor is not None and context.competitor["canonical_name"] == "Т-Банк"
    assert context.competitor_product is not None
    assert context.our_product is not None and context.our_product["canonical_name"] == "наш вклад"
    assert context.goal is not None and context.goal["goal_id"] == 1
    assert context.regulator is None
    assert context.path_length == 5


def test_extract_path_context_regulatory_scenario_no_competitor() -> None:
    """Синтетический путь через регулятора без конкурента — regulator/
    numeric_fact/our_product/goal заполнены, competitor остаётся None."""
    path_nodes = [
        {"labels": ["Signal"], "props": {"type": "regulatory", "raw_snippet": "тест"}},
        {"labels": ["Regulator"], "props": {"canonical_name": "ЦБ РФ"}},
        {"labels": ["NumericFact"], "props": {"kind": "key_rate", "value": 19.0}},
        {
            "labels": ["Product"],
            "props": {"canonical_name": "потребительский кредит", "owner": "OwnCompany"},
        },
        {"labels": ["Goal"], "props": {"goal_id": 2, "name": "цель", "level": "B-1"}},
    ]
    rel_types = ["MENTIONS", "SET_RATE", "HAS_RATE", "CONTRIBUTES_TO"]
    context = extract_path_context(path_nodes, rel_types)

    assert context.regulator is not None and context.regulator["canonical_name"] == "ЦБ РФ"
    assert context.numeric_fact is not None and context.numeric_fact["kind"] == "key_rate"
    assert context.our_product is not None
    assert context.goal is not None and context.goal["goal_id"] == 2
    assert context.competitor is None
    assert context.competitor_product is None


def test_compute_impact_dispatches_to_competitive_formula() -> None:
    context = PathContext(
        competitor={"canonical_name": "Т-Банк"},
        competitor_product={"canonical_name": "вклад"},
        our_product={"canonical_name": "наш вклад", "rate": 14.0, "polarity": "higher_is_threat"},
        competitor_value=18.0,
        signal={"type": "rate_change"},
    )
    result = compute_impact(context)
    assert result.value == 0.8  # (18-14)/5
    assert result.nature is None  # вне области доработки Части B


def test_compute_impact_no_specific_formula_returns_mid_score() -> None:
    """Путь найден, но состав не покрыт специфичной формулой (Часть B добавит
    регуляторную) — средний балл, сигнал не отсекается целиком."""
    context = PathContext(
        regulator={"canonical_name": "ЦБ РФ"},
        our_product={"canonical_name": "наш продукт"},
        signal={"type": "regulatory"},
    )
    result = compute_impact(context)
    assert result.value == 0.5
    assert result.nature is None


def test_freshness_decay() -> None:
    today = date(2026, 7, 7)
    assert compute_freshness(today, today) == 1.0
    month_ago = compute_freshness(date(2026, 6, 7), today)
    assert math.isclose(month_ago, math.exp(-0.03 * 30), rel_tol=1e-9)
    assert month_ago < 0.45


def test_proximity() -> None:
    assert compute_proximity(2) == 1.0
    assert compute_proximity(5) == 1.0 / 1.6
    assert compute_proximity(1) == 1.0  # короче прямого не бывает хуже


def test_is_stale_within_window() -> None:
    today = date(2026, 7, 17)
    assert is_stale(date(2026, 7, 1), today) is False  # 16 дней — свежо
    assert is_stale(date(2026, 6, 3), today) is False  # 44 дня — ещё в окне (45)


def test_is_stale_beyond_window() -> None:
    today = date(2026, 7, 17)
    # Ровно тот сценарий, который поднял техлид: новость 7-месячной давности
    # с большим impact не должна проходить порог, каким бы ни был score.
    assert is_stale(date(2025, 12, 26), today) is True
    assert is_stale(date(2026, 6, 1), today) is True  # 46 дней — за окном (45)


def test_portfolio_negative_when_substitute_more_marginal() -> None:
    # Наша маржа 0.02, замещаемый продукт 0.03: приток 60×0.02=1.2,
    # потеря 40×(0.03−0.02)=0.4 → net 0.8 — положительный
    assert math.isclose(portfolio_effect(0.02, [0.03]), 0.8)


def test_portfolio_no_substitutes_is_pure_gain() -> None:
    assert math.isclose(portfolio_effect(0.05, []), 3.0)


def test_total_score_weights() -> None:
    # Все факторы 1.0 → 1.0 (веса нормированы)
    assert math.isclose(total_score(1.0, 1.0, 1.0, 1.0), 1.0)
    assert math.isclose(total_score(1.0, 0.0, 0.0, 0.0), 0.4)


# ---------- Часть B: сценарий с регулятором (ключевая ставка ЦБ) ----------


def _key_rate_context(our_product_name: str) -> PathContext:
    return PathContext(
        signal={"type": "regulatory"},
        regulator={"canonical_name": "ЦБ РФ"},
        numeric_fact={"kind": "key_rate", "value": 19.0, "unit": "%"},
        our_product={"canonical_name": our_product_name, "category": "consumer_loan"},
    )


def test_compute_regulatory_impact_opportunity_for_consumer_loan() -> None:
    """Рост ключевой ставки — возможность для потребкредита (можно поднять
    свою ставку без потери конкурентоспособности), не угроза."""
    context = _key_rate_context("потребительский кредит")
    result = compute_regulatory_impact(context, macro_sensitivity_config())
    assert result.nature == "opportunity"
    assert result.value > 0  # 0.8 * 0.5 = 0.4 по текущему конфигу


def test_compute_regulatory_impact_threat_for_savings_account() -> None:
    """Тот же макропоказатель — угроза для накопительного счёта (дороже
    фондирование), impact_nature=threat, не opportunity."""
    context = _key_rate_context("накопительный счёт")
    result = compute_regulatory_impact(context, macro_sensitivity_config())
    assert result.nature == "threat"
    assert result.value > 0


def test_compute_regulatory_impact_no_sensitivity_configured_default() -> None:
    """Продукт без прописанной чувствительности к key_rate — дефолтный
    слабый балл 0.3, без nature, без падения."""
    context = _key_rate_context("брокерский счёт")  # нет в macro_sensitivity.yaml
    result = compute_regulatory_impact(context, macro_sensitivity_config())
    assert result.value == 0.3
    assert result.nature is None


def test_get_macro_sensitivity_missing_returns_none() -> None:
    assert get_macro_sensitivity(None, "накопительный счёт", macro_sensitivity_config()) is None
    assert get_macro_sensitivity("key_rate", None, macro_sensitivity_config()) is None
    assert get_macro_sensitivity("unknown_kind", "ипотека", macro_sensitivity_config()) is None


def test_compute_impact_dispatches_to_regulatory_formula() -> None:
    """Диспетчер compute_impact выбирает регуляторную формулу для состава
    (регулятор + числовой факт + наш продукт), без конкурента."""
    context = _key_rate_context("ипотека")
    result = compute_impact(context)
    assert result.nature == "threat"  # higher_is_threat_to_demand в конфиге
    assert result.value > 0
