"""Тактический скоринг угрозы (T2.8). Формулы — docs/SCORING.md.

score_signal() обходит граф от сигнала до наших целей, считает четыре
фактора и портфельный фильтр. Чистые функции отделены от Cypher —
тестируются без БД.
"""

import math
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import structlog
import yaml
from pydantic import BaseModel

from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

CONFIG_FILE = Path(__file__).parents[3] / "data" / "seed" / "scoring_config.yaml"


@lru_cache(maxsize=1)
def scoring_config() -> dict[str, Any]:
    with CONFIG_FILE.open() as f:
        config: dict[str, Any] = yaml.safe_load(f)
        return config


class PortfolioAnalysis(BaseModel):
    substitutes: list[str]
    net_effect: float
    verdict: str


class ScoredThreat(BaseModel):
    signal_id: str
    signal_type: str
    signal_date: date
    raw_snippet: str
    source_url: str
    competitor: str
    competitor_product: str | None
    competitor_value: float | None
    our_product: str
    our_value: float | None
    polarity: str | None
    goal_id: int
    goal_name: str | None
    goal_level: str | None
    impact: float
    freshness: float
    credibility: float
    proximity: float
    score: float
    passed_threshold: bool
    stale: bool  # старше max_signal_age_days — не проходит порог, каким бы ни был score
    portfolio: PortfolioAnalysis | None


# ---------- Чистые функции факторов ----------


def compute_impact(
    competitor_value: float | None,
    our_value: float | None,
    polarity: str | None,
    signal_type: str,
    has_related_theme: bool = False,
) -> float:
    config = scoring_config()
    if competitor_value is None or our_value is None or polarity is None:
        heuristics = config["impact_heuristics"]
        if signal_type == "regulatory":
            key = "regulatory_related_theme" if has_related_theme else "regulatory_default"
            return float(heuristics[key])
        return float(heuristics.get(signal_type, heuristics["default"]))

    raw_gap = competitor_value - our_value
    threat = raw_gap if polarity == "higher_is_threat" else -raw_gap
    if threat <= 0:
        return 0.0  # не угроза, а возможность
    return min(threat / float(config["impact_max_gap"]), 1.0)


def compute_freshness(signal_date: date, now: date) -> float:
    lambda_ = float(scoring_config()["freshness_lambda"])
    days_ago = max((now - signal_date).days, 0)
    return math.exp(-lambda_ * days_ago)


def is_stale(signal_date: date, now: date) -> bool:
    """Жёсткий возрастной потолок тактического сигнала (независимо от score).

    Экспоненциальный freshness сам по себе не отсекает старые новости — на
    формуле Score = 0.4·impact + 0.2·freshness + ... большой разрыв метрики
    (impact≈0.9) легко компенсирует почти нулевую свежесть, и семимесячная
    новость проходит порог наравне со свежей. «Тактическая» карточка по
    определению про быструю реакцию — событие старше max_signal_age_days не
    актуально для реакции сегодня, сколь бы большим ни был разрыв."""
    max_age = int(scoring_config()["max_signal_age_days"])
    return (now - signal_date).days > max_age


def compute_proximity(path_length: int) -> float:
    return 1.0 / (1.0 + 0.2 * max(path_length - 2, 0))


def portfolio_effect(
    our_margin: float,
    substitute_margins: list[float],
) -> float:
    """Чистый эффект прямой ценовой реакции с учётом каннибализации."""
    config = scoring_config()["portfolio"]
    expected_inflow = float(config["expected_inflow"])
    share = float(config["self_cannibalization_share"])

    inflow_from_competitor = expected_inflow * (1 - share)
    inflow_from_own = expected_inflow * share

    gain = inflow_from_competitor * our_margin
    if substitute_margins:
        weighted_sub_margin = sum(substitute_margins) / len(substitute_margins)
        loss = inflow_from_own * (weighted_sub_margin - our_margin)
    else:
        loss = 0.0
    return gain - loss


def total_score(impact: float, freshness: float, credibility: float, proximity: float) -> float:
    weights = scoring_config()["tactical_weights"]
    return float(
        weights["impact"] * impact
        + weights["freshness"] * freshness
        + weights["credibility"] * credibility
        + weights["proximity"] * proximity
    )


# ---------- Обход графа ----------

# Основной путь: сигнал → конкурент → его продукт → сегмент → наш продукт → цель.
# Значение метрики конкурента — MAX среди NumericFact{kind:'rate'} через HAS_RATE
# (если есть). Фильтр по kind='rate' обязателен: банки обычно публикуют один
# продукт с несколькими NumericFact разных kind (rate по срокам, но также
# limit/min_contribution — суммы вложений), без фильтра HAS_RATE подхватывает
# и их как "ставку". MAX, а не произвольный факт — конкурент почти всегда
# упоминает диапазон ставок по срокам, сравниваем по их лучшему предложению.
_PATHS_QUERY = """
MATCH path = (sig:Signal {signal_id: $signal_id})
       -[:MENTIONS]->(comp:Competitor)
       -[:LAUNCHED]->(cprod:Product)
       -[:TARGETS]->(seg:Segment)
       <-[:TARGETS]-(ourprod:Product {owner: 'OwnCompany'})
       -[:CONTRIBUTES_TO]->(goal:Goal)
WHERE comp.canonical_name <> 'OwnCompany'
OPTIONAL MATCH (cprod)-[:HAS_RATE]->(fact:NumericFact {kind: 'rate'})
OPTIONAL MATCH (sig)-[:CAME_FROM]->(src:Source)
WITH sig, comp, cprod, seg, ourprod, goal, length(path) AS path_length,
     coalesce(src.credibility, 0.5) AS credibility, max(fact.value) AS best_rate
RETURN sig.type AS signal_type, sig.date AS signal_date,
       sig.raw_snippet AS raw_snippet, sig.source_url AS source_url,
       sig.theme_slugs AS theme_slugs,
       comp.canonical_name AS competitor,
       cprod.canonical_name AS competitor_product,
       cprod.category AS competitor_category,
       coalesce(best_rate, cprod.rate) AS competitor_value,
       ourprod.canonical_name AS our_product,
       ourprod.category AS our_category,
       ourprod.rate AS our_value, ourprod.polarity AS polarity,
       ourprod.margin AS our_margin,
       goal.goal_id AS goal_id, goal.name AS goal_name, goal.level AS goal_level,
       path_length, credibility
"""

# Fallback без сегмента: продукт конкурента и наш продукт одной категории.
# TODO: продуктовое решение — обсудить с командой: достаточно ли совпадения
# категории, когда LLM не извлекла сегмент.
_PATHS_BY_CATEGORY_QUERY = """
MATCH (sig:Signal {signal_id: $signal_id})
       -[:MENTIONS]->(comp:Competitor)
       -[:LAUNCHED]->(cprod:Product),
      (ourprod:Product {owner: 'OwnCompany'})
       -[:CONTRIBUTES_TO]->(goal:Goal)
WHERE comp.canonical_name <> 'OwnCompany'
  AND cprod.category IS NOT NULL AND cprod.category = ourprod.category
OPTIONAL MATCH (cprod)-[:HAS_RATE]->(fact:NumericFact {kind: 'rate'})
OPTIONAL MATCH (sig)-[:CAME_FROM]->(src:Source)
WITH sig, comp, cprod, ourprod, goal,
     coalesce(src.credibility, 0.5) AS credibility, max(fact.value) AS best_rate
RETURN sig.type AS signal_type, sig.date AS signal_date,
       sig.raw_snippet AS raw_snippet, sig.source_url AS source_url,
       sig.theme_slugs AS theme_slugs,
       comp.canonical_name AS competitor,
       cprod.canonical_name AS competitor_product,
       cprod.category AS competitor_category,
       coalesce(best_rate, cprod.rate) AS competitor_value,
       ourprod.canonical_name AS our_product,
       ourprod.category AS our_category,
       ourprod.rate AS our_value, ourprod.polarity AS polarity,
       ourprod.margin AS our_margin,
       goal.goal_id AS goal_id, goal.name AS goal_name, goal.level AS goal_level,
       5 AS path_length,
       credibility
"""

_SUBSTITUTES_QUERY = """
MATCH (our:Product {owner: 'OwnCompany', canonical_name: $name})
      -[:SUBSTITUTES]-(sub:Product {owner: 'OwnCompany'})
RETURN DISTINCT sub.canonical_name AS name, sub.margin AS margin
"""


async def _portfolio(our_product: str, our_margin: float | None) -> PortfolioAnalysis | None:
    if our_margin is None:
        return None
    rows = await neo4j_client.execute_read(_SUBSTITUTES_QUERY, name=our_product)
    substitutes = [r["name"] for r in rows]
    margins = [r["margin"] for r in rows if r["margin"] is not None]
    net = portfolio_effect(our_margin, margins)
    if not substitutes:
        verdict = "каннибализации нет — прямая реакция допустима"
    elif net >= 0:
        verdict = f"чистый эффект положительный ({net:.1f}) — прямая реакция допустима"
    else:
        verdict = (
            f"прямая ценовая реакция каннибализирует {', '.join(substitutes)} "
            f"(чистый эффект {net:.1f}) — искать неценовые варианты"
        )
    return PortfolioAnalysis(substitutes=substitutes, net_effect=round(net, 2), verdict=verdict)


def _comparable_categories(a: str | None, b: str | None) -> bool:
    """Сравнимы ли продукты: одна категория или одна группа из конфига.

    Иначе ставка вклада конкурента «угрожала» бы нашему кредиту через
    общий сегмент. Неизвестная категория считается сравнимой.
    """
    if a is None or b is None or a == b:
        return True
    for group in scoring_config().get("comparable_categories", []):
        if a in group and b in group:
            return True
    return False


async def score_signal(signal_id: str, now: date | None = None) -> list[ScoredThreat]:
    """Все пути сигнал→цель со скорингом; выше порога — passed_threshold."""
    now = now or date.today()
    rows = await neo4j_client.execute_read(_PATHS_QUERY, signal_id=signal_id)
    if not rows:
        rows = await neo4j_client.execute_read(_PATHS_BY_CATEGORY_QUERY, signal_id=signal_id)
    threshold = float(scoring_config()["tactical_threshold"])

    threats = []
    for row in rows:
        if not _comparable_categories(row["competitor_category"], row["our_category"]):
            continue
        signal_date = row["signal_date"].to_native()
        impact = compute_impact(
            competitor_value=row["competitor_value"],
            our_value=row["our_value"],
            polarity=row["polarity"],
            signal_type=row["signal_type"],
            has_related_theme=bool(row["theme_slugs"]),
        )
        freshness = compute_freshness(signal_date, now)
        proximity = compute_proximity(row["path_length"])
        credibility = float(row["credibility"])
        score = total_score(impact, freshness, credibility, proximity)
        stale = is_stale(signal_date, now)
        threats.append(
            ScoredThreat(
                signal_id=signal_id,
                signal_type=row["signal_type"],
                signal_date=signal_date,
                raw_snippet=row["raw_snippet"],
                source_url=row["source_url"],
                competitor=row["competitor"],
                competitor_product=row["competitor_product"],
                competitor_value=row["competitor_value"],
                our_product=row["our_product"],
                our_value=row["our_value"],
                polarity=row["polarity"],
                goal_id=row["goal_id"],
                goal_name=row["goal_name"],
                goal_level=row["goal_level"],
                impact=round(impact, 4),
                freshness=round(freshness, 4),
                credibility=credibility,
                proximity=round(proximity, 4),
                score=round(score, 4),
                passed_threshold=score >= threshold and not stale,
                stale=stale,
                portfolio=await _portfolio(row["our_product"], row["our_margin"]),
            )
        )
    threats.sort(key=lambda t: -t.score)
    log.info(
        "signal_scored",
        signal_id=signal_id,
        paths=len(threats),
        passed=sum(t.passed_threshold for t in threats),
    )
    return threats
