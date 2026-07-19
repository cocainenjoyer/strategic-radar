"""Тактический скоринг угрозы (T2.8, гибкий обход — архитектурное ревью
2026-07-17). Формулы — docs/SCORING.md.

score_signal() обходит граф от сигнала до наших целей ПУТЯМИ ПЕРЕМЕННОЙ
ДЛИНЫ (не жёстким Cypher-шаблоном под один сценарий "конкурент запустил
похожий продукт") и считает четыре фактора и портфельный фильтр. Состав
найденного пути (PathContext) определяет, какая формула Impact применяется —
конкурентная, регуляторная (Часть B) или средний балл, если специфичной
формулы для такого состава пока нет. Чистые функции отделены от Cypher —
тестируются без БД.
"""

import math
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import structlog
import yaml
from pydantic import BaseModel

from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

CONFIG_FILE = Path(__file__).parents[3] / "data" / "seed" / "scoring_config.yaml"
MACRO_SENSITIVITY_FILE = Path(__file__).parents[3] / "data" / "seed" / "macro_sensitivity.yaml"


@lru_cache(maxsize=1)
def scoring_config() -> dict[str, Any]:
    with CONFIG_FILE.open() as f:
        config: dict[str, Any] = yaml.safe_load(f)
        return config


@lru_cache(maxsize=1)
def macro_sensitivity_config() -> dict[str, Any]:
    with MACRO_SENSITIVITY_FILE.open() as f:
        config: dict[str, Any] = yaml.safe_load(f)
        return config


def get_macro_sensitivity(
    fact_kind: str | None, our_product_name: str | None, config: dict[str, Any]
) -> dict[str, Any] | None:
    """Чувствительность (polarity, weight, rationale) для пары (тип
    макропоказателя, наш продукт), или None если связь не задана в
    data/seed/macro_sensitivity.yaml.

    Матчинг по canonical_name продукта, не по category — см. коммент в
    самом macro_sensitivity.yaml почему (продукты одной категории могут
    иметь разную чувствительность к одному макропоказателю)."""
    if fact_kind is None or our_product_name is None:
        return None
    for block in config.get("regulatory_sensitivities", []):
        if block.get("fact_kind") != fact_kind:
            continue
        for entry in block.get("affects_products", []):
            if entry.get("product") == our_product_name:
                result: dict[str, Any] = entry
                return result
    return None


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
    # Конкурентный сценарий — может отсутствовать (например, сценарий
    # с регулятором, Часть B, не про конкурента вовсе).
    competitor: str | None
    competitor_product: str | None
    competitor_value: float | None
    regulator: str | None = None
    our_product: str
    our_value: float | None
    polarity: str | None
    goal_id: int
    goal_name: str | None
    goal_level: str | None
    impact: float
    # threat/opportunity — заполняется только регуляторным сценарием (Часть B);
    # None для конкурентного (там знак уже заложен в impact: 0.0 = не угроза,
    # см. compute_competitive_impact — вне области этой доработки).
    impact_nature: Literal["threat", "opportunity"] | None = None
    freshness: float
    credibility: float
    proximity: float
    score: float
    passed_threshold: bool
    stale: bool  # старше max_signal_age_days — не проходит порог, каким бы ни был score
    portfolio: PortfolioAnalysis | None


class PathContext(BaseModel):
    """Состав найденного пути сигнал→цель — узлы группированы по роли, а не
    предполагаются заранее по жёсткому шаблону. Большинство полей Optional:
    какие узлы реально встретятся, зависит от типа сигнала (конкурентный
    сценарий не даст regulator/numeric_fact, регуляторный — competitor)."""

    signal: dict[str, Any] | None = None
    competitor: dict[str, Any] | None = None
    regulator: dict[str, Any] | None = None
    competitor_product: dict[str, Any] | None = None
    our_product: dict[str, Any] | None = None
    numeric_fact: dict[str, Any] | None = None
    goal: dict[str, Any] | None = None
    path_length: int = 0
    # Разрешается один раз в score_signal() ДО вызова compute_impact() (см.
    # _best_rate) — не часть топологии пути, но нужно и для impact, и для
    # ScoredThreat.competitor_value; отдельное поле, чтобы не резолвить дважды.
    competitor_value: float | None = None


def extract_path_context(
    path_nodes: list[dict[str, Any]], path_rel_types: list[str]
) -> PathContext:
    """Собирает контекст скоринга из узлов гибкого пути, не предполагая
    заранее, какие типы узлов встретятся (A часть архитектурного ревью)."""
    context = PathContext(path_length=len(path_rel_types))
    for node in path_nodes:
        labels = node["labels"]
        props = node["props"]
        if "Signal" in labels:
            context.signal = props
        elif "Competitor" in labels:
            context.competitor = props
        elif "Regulator" in labels:
            context.regulator = props
        elif "Product" in labels and props.get("owner") == "OwnCompany":
            context.our_product = props
        elif "Product" in labels:
            context.competitor_product = props
        elif "NumericFact" in labels:
            context.numeric_fact = props
        elif "Goal" in labels:
            context.goal = props
    return context


# ---------- Чистые функции факторов ----------


def compute_competitive_impact(
    competitor_value: float | None,
    our_value: float | None,
    polarity: str | None,
    signal_type: str,
    has_related_theme: bool = False,
) -> float:
    """Формула для конкурентного сценария (сигнал упоминает конкурента с его
    продуктом) — сравнение метрик конкурента и нашей, с учётом polarity.
    Вынесена из бывшего единственного compute_impact() без изменений в самой
    формуле — просто рефакторинг под ветвление по составу пути (см.
    compute_impact ниже)."""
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


class ImpactResult(BaseModel):
    value: float
    # threat/opportunity — доходит до Слоя 5 (recommend.md), чтобы LLM
    # формулировала варианты как защиту от угрозы или как использование
    # возможности, а не всегда одинаково (Часть B).
    nature: Literal["threat", "opportunity"] | None = None


def compute_impact(context: PathContext) -> ImpactResult:
    """Ветвление по составу найденного пути, не по единственному жёсткому
    сценарию (A часть архитектурного ревью 2026-07-17). Конкурентный состав —
    точная формула сравнения метрик; регуляторный (Регулятор+числовой
    макропоказатель+наш продукт, Часть B) — через macro_sensitivity.yaml;
    для прочих составов путей специфичной формулы нет — путь найден, но не
    отсекаем сигнал целиком, средний балл для ручного ревью.

    context.competitor_value должен быть уже разрешён вызывающим кодом (см.
    _best_rate) ДО вызова — здесь чистая синхронная функция, тестируется без
    БД, как и раньше."""
    if context.competitor and context.competitor_product and context.our_product:
        value = compute_competitive_impact(
            competitor_value=context.competitor_value,
            our_value=context.our_product.get("rate"),
            polarity=context.our_product.get("polarity"),
            signal_type=(context.signal or {}).get("type", "other"),
            has_related_theme=bool((context.signal or {}).get("theme_slugs")),
        )
        return ImpactResult(value=value)
    if context.regulator and context.numeric_fact and context.our_product:
        return compute_regulatory_impact(context, macro_sensitivity_config())
    return ImpactResult(value=0.5)


def compute_regulatory_impact(
    context: PathContext, macro_config: dict[str, Any]
) -> ImpactResult:
    """Impact для регуляторного сценария (Часть B) — не сравнение метрик (у
    регулятора нет "нашего аналога"), а чувствительность нашего продукта к
    типу макропоказателя из data/seed/macro_sensitivity.yaml. Знак итогового
    балла зависит от polarity: threat_to_* → это угроза, *_opportunity —
    тоже релевантный сигнал, но не угроза (вес приглушается вдвое — Часть B
    прямо просит не считать возможность "равнозначной" угрозе по силе)."""
    assert context.numeric_fact is not None
    assert context.our_product is not None
    fact_kind = context.numeric_fact.get("kind")
    our_product_name = context.our_product.get("canonical_name")
    sensitivity = get_macro_sensitivity(fact_kind, our_product_name, macro_config)
    if sensitivity is None:
        return ImpactResult(value=0.3)  # связь не прописана — слабый балл, не ноль

    polarity = str(sensitivity["polarity"])
    weight = float(sensitivity["weight"])
    if "threat" in polarity:
        return ImpactResult(value=weight, nature="threat")
    return ImpactResult(value=weight * 0.5, nature="opportunity")


_BEST_RATE_QUERY = """
MATCH (p:Product {canonical_name: $name, owner: $owner})-[:HAS_RATE]->(f:NumericFact {kind: 'rate'})
RETURN max(f.value) AS best_rate
"""


async def _best_rate(product_props: dict[str, Any]) -> float | None:
    """Значение ставки продукта конкурента — MAX среди NumericFact{kind:'rate'}
    через HAS_RATE. На гибком пути к цели NumericFact обычно НЕ лежит на самом
    пути (это боковая ветка от продукта, не ведущая к Goal), поэтому это
    отдельный точечный запрос по идентичности продукта, а не чтение из
    PathContext — тот же приём, что уже применяется для credibility ниже.
    Без него конкурентные баллы просели бы к эвристике по умолчанию (0.3)
    почти во всех случаях — не "путь найден, но нет формулы", а буквальная
    регрессия точности для уже работавшего сценария."""
    name = product_props.get("canonical_name")
    owner = product_props.get("owner")
    if not name or not owner:
        return None
    rows = await neo4j_client.execute_read(_BEST_RATE_QUERY, name=name, owner=owner)
    best = rows[0]["best_rate"] if rows else None
    return float(best) if best is not None else product_props.get("rate")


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


# ---------- Обход графа (гибкий, переменной длины — A часть ревью) ----------

# Путь переменной длины сигнал→цель, БЕЗ предположения о конкретной
# топологии (не только "конкурент→продукт→сегмент→наш продукт" — тот же
# запрос находит путь и для сценария с регулятором, Часть B, и для любого
# другого состава, который появится в графе позже).
#
# NONE(... ManagementLevel OR Manager) — не даём пути проходить через
# служебные узлы иерархии менеджмента, они не несут смысловой связи, только
# структурную (иначе сигнал мог бы "дотянуться" до чужой цели через
# Manager-OWNS_GOAL-другая цель).
# ALL(nodes(path)[1..-1] WHERE NOT n:Signal) — путь не проходит через ДРУГИЕ
# промежуточные Signal (кроме стартового), иначе можно случайно склеить два
# разных события в один путь.
_FLEXIBLE_PATH_QUERY = """
MATCH path = (sig:Signal {signal_id: $signal_id})-[*1..5]-(goal:Goal)
WHERE NONE(n IN nodes(path) WHERE n:ManagementLevel OR n:Manager)
  AND ALL(n IN nodes(path)[1..-1] WHERE NOT n:Signal)
RETURN [n IN nodes(path) | {labels: labels(n), props: properties(n)}] AS path_nodes,
       [r IN relationships(path) | type(r)] AS path_rel_types,
       length(path) AS path_length
ORDER BY path_length ASC
"""

_SIGNAL_CREDIBILITY_QUERY = """
MATCH (sig:Signal {signal_id: $signal_id})
OPTIONAL MATCH (sig)-[:CAME_FROM]->(src:Source)
RETURN coalesce(src.credibility, 0.5) AS credibility
"""

# Категорийное сопоставление — доменное правило ("сравнивать продукты одной
# категории"), не форма графа. LLM часто не извлекает TARGETS->Segment для
# продукта конкурента (частый пробел, не путать с отсутствием связи вообще) —
# тогда _FLEXIBLE_PATH_QUERY честно не находит путь через общий сегмент, и
# это корректно: такого пути в графе действительно нет. Раньше это маскировал
# _PATHS_BY_CATEGORY_QUERY — но тот вообще не был путём в графе, а склеивал
# два несвязанных MATCH через совпадение category в WHERE (не топология, а
# фиктивная связь). Здесь — то же самое доменное правило, но честно как
# отдельное обогащение "по категории", не выдаваемое за найденный путь по
# рёбрам: применяется только когда прямого пути нет вообще.
_MENTIONED_COMPETITOR_PRODUCTS_QUERY = """
MATCH (sig:Signal {signal_id: $signal_id})-[:MENTIONS]->(comp:Competitor),
      (comp)-[:LAUNCHED]->(cprod:Product),
      (sig)-[:MENTIONS]->(cprod)
WHERE comp.canonical_name <> 'OwnCompany' AND cprod.category IS NOT NULL
RETURN DISTINCT comp.canonical_name AS competitor, properties(cprod) AS competitor_product
"""
# (sig)-[:MENTIONS]->(cprod) обязателен: Competitor — узел, общий для ВСЕХ
# сигналов, где он упоминался, и LAUNCHED копится по всей истории графа.
# Без этого условия конкурент, упомянутый в ЭТОМ сигнале по одному поводу,
# подтягивал бы и продукты, запущенные им по СОВСЕМ ДРУГИМ сигналам (нашёл
# на живых данных: "дом рф" в статье про ипотеку заодно подтягивал их же
# "мой дом" — вклад из декабрьской статьи, никак не связанный с этим
# событием) — ложные несвязанные карточки, проверка на здравый смысл это бы
# не прошла.

_OUR_PRODUCTS_WITH_GOAL_QUERY = """
MATCH (p:Product {owner: 'OwnCompany'})-[:CONTRIBUTES_TO]->(goal:Goal)
RETURN properties(p) AS our_product, properties(goal) AS goal
"""

# Макро-обогащение (Часть B, регуляторный сценарий): та же природа проблемы,
# что и с категориями выше — у макропоказателя (ключевая ставка ЦБ и т.п.)
# нет содержательного графового ребра к каждому конкретному нашему продукту
# (см. коммент в data/seed/macro_sensitivity.yaml), мост — доменная
# конфигурация, не топология. И (sig)-[:MENTIONS]->(fact) здесь так же
# обязателен, как и для _MENTIONED_COMPETITOR_PRODUCTS_QUERY выше: Regulator
# — общий узел, копящий SET_RATE по всей истории графа, без прямого
# упоминания факта ИМЕННО этим сигналом подтянулся бы любой исторический
# ключевой-ставочный факт того же регулятора.
_MENTIONED_REGULATOR_FACTS_QUERY = """
MATCH (sig:Signal {signal_id: $signal_id})-[:MENTIONS]->(reg:Regulator),
      (sig)-[:MENTIONS]->(fact:NumericFact),
      (reg)-[:SET_RATE]->(fact)
WHERE reg.canonical_name <> 'OwnCompany'
RETURN DISTINCT reg.canonical_name AS regulator, properties(fact) AS numeric_fact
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
    """Все пути сигнал→цель со скорингом; выше порога — passed_threshold.

    Обход — один гибкий запрос переменной длины (_FLEXIBLE_PATH_QUERY), не
    два жёстких шаблона под конкретные сценарии. Состав найденного пути
    (PathContext) определяет формулу Impact — см. compute_impact."""
    now = now or date.today()
    rows = await neo4j_client.execute_read(_FLEXIBLE_PATH_QUERY, signal_id=signal_id)
    threshold = float(scoring_config()["tactical_threshold"])

    credibility_rows = await neo4j_client.execute_read(
        _SIGNAL_CREDIBILITY_QUERY, signal_id=signal_id
    )
    credibility = float(credibility_rows[0]["credibility"]) if credibility_rows else 0.5

    threats: list[ScoredThreat] = []
    seen: set[tuple[str | None, str, str, int | None]] = set()
    for row in rows:
        context = extract_path_context(row["path_nodes"], row["path_rel_types"])
        if context.our_product is None or context.goal is None or context.signal is None:
            continue  # путь не довёл ни до нашего продукта, ни до цели
        if context.competitor and context.competitor.get("canonical_name") == "OwnCompany":
            continue  # свой же узел по ошибке не считаем "конкурентом"

        our_category = context.our_product.get("category")
        competitor_category = (
            context.competitor_product.get("category") if context.competitor_product else None
        )
        if context.competitor_product and not _comparable_categories(
            competitor_category, our_category
        ):
            continue

        dedup_key = _dedup_key(context)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        threats.append(
            await _build_threat(signal_id, context, credibility, threshold, now)
        )

    signal_rows = await neo4j_client.execute_read(
        "MATCH (s:Signal {signal_id: $id}) RETURN properties(s) AS signal", id=signal_id
    )
    signal_props = signal_rows[0]["signal"] if signal_rows else None
    our_products: list[dict[str, Any]] | None = None  # ленивая загрузка, нужна не всегда

    async def _our_products() -> list[dict[str, Any]]:
        nonlocal our_products
        if our_products is None:
            our_products = await neo4j_client.execute_read(_OUR_PRODUCTS_WITH_GOAL_QUERY)
        return our_products

    # Категорийное обогащение (доменное правило, не топология — см. коммент
    # у _MENTIONED_COMPETITOR_PRODUCTS_QUERY): конкуренты, упомянутые сигналом
    # с продуктом нужной категории, но не нашедшие пути к цели через граф
    # (частый случай — LLM не извлекла TARGETS->Segment для их продукта).
    if signal_props is not None:
        mentioned = await neo4j_client.execute_read(
            _MENTIONED_COMPETITOR_PRODUCTS_QUERY, signal_id=signal_id
        )
        for m in mentioned:
            if m["competitor"] == "OwnCompany":
                continue
            for ours in await _our_products():
                if not _comparable_categories(
                    m["competitor_product"].get("category"), ours["our_product"].get("category")
                ):
                    continue
                context = PathContext(
                    signal=signal_props,
                    competitor={"canonical_name": m["competitor"]},
                    competitor_product=m["competitor_product"],
                    our_product=ours["our_product"],
                    goal=ours["goal"],
                    path_length=5,  # нет реального пути — тот же порядок, что был у fallback
                )
                dedup_key = _dedup_key(context)
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)
                threats.append(
                    await _build_threat(signal_id, context, credibility, threshold, now)
                )

        # Макро-обогащение (Часть B) — см. коммент у
        # _MENTIONED_REGULATOR_FACTS_QUERY. В отличие от категорийного,
        # синтезируем контекст ТОЛЬКО когда чувствительность явно прописана —
        # иначе любая регуляторная новость плодила бы слабые угрозы всем
        # 8 нашим продуктам сразу (compute_regulatory_impact даёт дефолт 0.3
        # только когда путь УЖЕ найден каким-то другим способом, не как повод
        # тут создавать путь из ничего).
        regulator_facts = await neo4j_client.execute_read(
            _MENTIONED_REGULATOR_FACTS_QUERY, signal_id=signal_id
        )
        macro_config = macro_sensitivity_config()
        for rf in regulator_facts:
            for ours in await _our_products():
                sensitivity = get_macro_sensitivity(
                    rf["numeric_fact"].get("kind"),
                    ours["our_product"].get("canonical_name"),
                    macro_config,
                )
                if sensitivity is None:
                    continue
                context = PathContext(
                    signal=signal_props,
                    regulator={"canonical_name": rf["regulator"]},
                    numeric_fact=rf["numeric_fact"],
                    our_product=ours["our_product"],
                    goal=ours["goal"],
                    path_length=5,
                )
                dedup_key = _dedup_key(context)
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)
                threats.append(
                    await _build_threat(signal_id, context, credibility, threshold, now)
                )

    threats.sort(key=lambda t: -t.score)
    log.info(
        "signal_scored",
        signal_id=signal_id,
        paths=len(threats),
        passed=sum(t.passed_threshold for t in threats),
    )
    return threats


def _dedup_key(context: PathContext) -> tuple[str | None, str, str, int | None]:
    our = context.our_product or {}
    goal = context.goal or {}
    return (
        (context.competitor or {}).get("canonical_name")
        or (context.regulator or {}).get("canonical_name"),
        our.get("canonical_name", ""),
        our.get("owner", ""),
        goal.get("goal_id"),
    )


async def _build_threat(
    signal_id: str, context: PathContext, credibility: float, threshold: float, now: date
) -> ScoredThreat:
    assert context.our_product is not None
    assert context.goal is not None
    assert context.signal is not None

    if context.competitor_product:
        context.competitor_value = await _best_rate(context.competitor_product)

    signal_date = context.signal["date"].to_native()
    impact_result = compute_impact(context)
    impact = impact_result.value
    freshness = compute_freshness(signal_date, now)
    proximity = compute_proximity(context.path_length)
    score = total_score(impact, freshness, credibility, proximity)
    stale = is_stale(signal_date, now)

    return ScoredThreat(
        signal_id=signal_id,
        signal_type=context.signal.get("type", "other"),
        signal_date=signal_date,
        raw_snippet=context.signal.get("raw_snippet", ""),
        source_url=context.signal.get("source_url", ""),
        competitor=(context.competitor or {}).get("canonical_name"),
        competitor_product=(context.competitor_product or {}).get("canonical_name"),
        competitor_value=context.competitor_value,
        regulator=(context.regulator or {}).get("canonical_name"),
        our_product=context.our_product.get("canonical_name", ""),
        our_value=context.our_product.get("rate"),
        polarity=context.our_product.get("polarity"),
        goal_id=context.goal.get("goal_id"),
        goal_name=context.goal.get("name"),
        goal_level=context.goal.get("level"),
        impact=round(impact, 4),
        impact_nature=impact_result.nature,
        freshness=round(freshness, 4),
        credibility=credibility,
        proximity=round(proximity, 4),
        score=round(score, 4),
        passed_threshold=score >= threshold and not stale,
        stale=stale,
        portfolio=await _portfolio(
            context.our_product.get("canonical_name", ""),
            context.our_product.get("margin"),
        ),
    )
