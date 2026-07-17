"""Юнит-тесты чистых функций тактического скоринга (docs/SCORING.md)."""

import math
from datetime import date

from app.layer4_analytics.tactical_scorer import (
    compute_freshness,
    compute_impact,
    compute_proximity,
    is_stale,
    portfolio_effect,
    total_score,
)


def test_impact_higher_is_threat() -> None:
    # Конкурент 18%, мы 14%, разрыв 4 из max_gap 5 → 0.8
    assert compute_impact(18.0, 14.0, "higher_is_threat", "rate_change") == 0.8


def test_impact_opportunity_is_zero() -> None:
    # Конкурент ниже нас при higher_is_threat — возможность, не угроза
    assert compute_impact(12.0, 14.0, "higher_is_threat", "rate_change") == 0.0


def test_impact_lower_is_threat() -> None:
    # Кредит: конкурент дешевле на 2.5 → угроза 0.5
    assert compute_impact(19.5, 22.0, "lower_is_threat", "rate_change") == 0.5


def test_impact_caps_at_one() -> None:
    assert compute_impact(30.0, 14.0, "higher_is_threat", "rate_change") == 1.0


def test_impact_heuristics_without_values() -> None:
    assert compute_impact(None, None, None, "regulatory", has_related_theme=True) == 0.7
    assert compute_impact(None, None, None, "regulatory", has_related_theme=False) == 0.4
    assert compute_impact(None, None, None, "m_and_a") == 0.6
    assert compute_impact(None, None, None, "product_launch") == 0.5
    assert compute_impact(None, None, None, "strategy_announcement") == 0.45
    assert compute_impact(None, None, None, "partnership") == 0.35
    assert compute_impact(None, None, None, "financial_results") == 0.3
    assert compute_impact(None, None, None, "personnel") == 0.2
    assert compute_impact(None, None, None, "other") == 0.3  # default, тип вне таблицы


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
