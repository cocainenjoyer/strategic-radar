"""Дедупликация и валидация сигналов перед агрегацией в тайм-серии (A2).

Один и тот же реальный ход конкурента часто освещают несколько источников
(frank_media + rbc в одну неделю) — без дедупа это удвоило бы mention_count
и исказило TrendStrength. `deduplicate_and_validate()` — чистая функция:
группирует по fingerprint (конкурент, продукт, тип сигнала, ISO-неделя),
из группы оставляет самый credibility-достоверный сигнал каноническим,
остальные помечает `is_duplicate_of` (не удаляются — трассируемость).
Отдельно, независимо от дублей — сигналы с низкой confidence по теме
помечаются `excluded_from_timeseries`.

`validate_and_flag()` — обвязка поверх графа: вызывается в конце пайплайна
извлечения (после write_extraction), находит сигналы той же недели/типа/пары
конкурент-продукт, пересчитывает группу целиком и пишет флаги в Neo4j.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from hashlib import sha256

import structlog

from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

CONFIDENCE_EXCLUSION_THRESHOLD = 0.3


@dataclass(frozen=True)
class SignalRecord:
    """Лёгкий DTO сигнала для дедупа — не весь граф, только то, что нужно
    для fingerprint и решения о дубле/исключении из тайм-серий."""

    signal_id: str
    signal_type: str
    date: date
    credibility: float
    max_confidence: float
    competitor: str | None = None
    product: str | None = None


@dataclass(frozen=True)
class ValidationResult:
    signal_id: str
    is_duplicate_of: str | None
    excluded_from_timeseries: bool


def fingerprint(signal: SignalRecord) -> str | None:
    """Хеш (конкурент, продукт, тип, ISO-неделя). Без конкурента И продукта
    сразу (например, общерегуляторная новость без адресата) fingerprint не
    строим — None, дедуп такому сигналу не применяется, только confidence-
    фильтр (иначе все regulatory-новости одной недели схлопнулись бы в одну)."""
    if signal.competitor is None and signal.product is None:
        return None
    iso_year, iso_week, _ = signal.date.isocalendar()
    key = f"{signal.competitor}|{signal.product}|{signal.signal_type}|{iso_year}-{iso_week}"
    return sha256(key.encode()).hexdigest()


def deduplicate_and_validate(
    signals: list[SignalRecord],
    confidence_threshold: float = CONFIDENCE_EXCLUSION_THRESHOLD,
) -> list[ValidationResult]:
    """Пересчитывает флаги для всей переданной группы сигналов с нуля —
    идемпотентно, порядок вызова не важен. Внутри одного fingerprint
    каноническим становится сигнал с самым высоким credibility источника,
    остальные — is_duplicate_of. Confidence-исключение считается отдельно
    от дублей (не только у неканонических)."""
    by_fingerprint: dict[str, list[SignalRecord]] = defaultdict(list)
    unique: list[SignalRecord] = []
    for s in signals:
        fp = fingerprint(s)
        if fp is None:
            unique.append(s)
        else:
            by_fingerprint[fp].append(s)

    results: list[ValidationResult] = []
    for s in unique:
        results.append(
            ValidationResult(
                signal_id=s.signal_id,
                is_duplicate_of=None,
                excluded_from_timeseries=s.max_confidence < confidence_threshold,
            )
        )
    for group in by_fingerprint.values():
        keeper = max(group, key=lambda s: s.credibility)
        for s in group:
            results.append(
                ValidationResult(
                    signal_id=s.signal_id,
                    is_duplicate_of=keeper.signal_id if s is not keeper else None,
                    excluded_from_timeseries=s.max_confidence < confidence_threshold,
                )
            )
    return results


# Собственный конкурент/продукт сигнала — первая пара MENTIONS->Competitor
# ->LAUNCHED->Product (упрощение: у сигнала может быть несколько упомянутых
# конкурентов, для fingerprint берём один главный, как и tactical_scorer.py).
_FETCH_SIGNAL = """
MATCH (sig:Signal {signal_id: $signal_id})
OPTIONAL MATCH (sig)-[:MENTIONS]->(comp:Competitor)-[:LAUNCHED]->(prod:Product)
OPTIONAL MATCH (sig)-[:CAME_FROM]->(src:Source)
RETURN sig.type AS signal_type, sig.date AS date, sig.theme_confidence AS max_confidence,
       coalesce(src.credibility, 0.5) AS credibility,
       comp.canonical_name AS competitor, prod.canonical_name AS product
LIMIT 1
"""

_FETCH_SAME_WEEK_GROUP = """
MATCH (sig:Signal)-[:MENTIONS]->(comp:Competitor {canonical_name: $competitor})
      -[:LAUNCHED]->(prod:Product {canonical_name: $product})
WHERE sig.type = $signal_type
  AND sig.date >= date($week_start) AND sig.date <= date($week_end)
OPTIONAL MATCH (sig)-[:CAME_FROM]->(src:Source)
RETURN DISTINCT sig.signal_id AS signal_id, sig.type AS signal_type, sig.date AS date,
       sig.theme_confidence AS max_confidence,
       coalesce(src.credibility, 0.5) AS credibility,
       $competitor AS competitor, $product AS product
"""

_SET_FLAGS = """
MATCH (sig:Signal {signal_id: $signal_id})
SET sig.is_duplicate_of = $is_duplicate_of,
    sig.excluded_from_timeseries = $excluded_from_timeseries
"""


def _iso_week_bounds(d: date) -> tuple[date, date]:
    iso_year, iso_week, _ = d.isocalendar()
    monday = date.fromisocalendar(iso_year, iso_week, 1)
    sunday = date.fromisocalendar(iso_year, iso_week, 7)
    return monday, sunday


async def validate_and_flag(signal_id: str) -> ValidationResult:
    """Вызывать сразу после write_extraction(). Пересчитывает группу дублей
    целиком (включая уже существующие сигналы той же недели) и проставляет
    is_duplicate_of/excluded_from_timeseries всем её участникам в графе."""
    rows = await neo4j_client.execute_read(_FETCH_SIGNAL, signal_id=signal_id)
    if not rows:
        raise ValueError(f"сигнал {signal_id} не найден в графе")
    row = rows[0]
    new_signal = SignalRecord(
        signal_id=signal_id,
        signal_type=row["signal_type"],
        date=row["date"].to_native(),
        credibility=float(row["credibility"]),
        max_confidence=float(row["max_confidence"] or 0.0),
        competitor=row["competitor"],
        product=row["product"],
    )

    if new_signal.competitor is None or new_signal.product is None:
        result = deduplicate_and_validate([new_signal])[0]
        await neo4j_client.execute_write(
            _SET_FLAGS,
            signal_id=result.signal_id,
            is_duplicate_of=result.is_duplicate_of,
            excluded_from_timeseries=result.excluded_from_timeseries,
        )
        return result

    week_start, week_end = _iso_week_bounds(new_signal.date)
    existing_rows = await neo4j_client.execute_read(
        _FETCH_SAME_WEEK_GROUP,
        competitor=new_signal.competitor,
        product=new_signal.product,
        signal_type=new_signal.signal_type,
        week_start=str(week_start),
        week_end=str(week_end),
    )
    group = {
        r["signal_id"]: SignalRecord(
            signal_id=r["signal_id"],
            signal_type=r["signal_type"],
            date=r["date"].to_native(),
            credibility=float(r["credibility"]),
            max_confidence=float(r["max_confidence"] or 0.0),
            competitor=r["competitor"],
            product=r["product"],
        )
        for r in existing_rows
    }
    group[new_signal.signal_id] = new_signal  # гарантируем актуальные данные нового

    results = deduplicate_and_validate(list(group.values()))
    for result in results:
        await neo4j_client.execute_write(
            _SET_FLAGS,
            signal_id=result.signal_id,
            is_duplicate_of=result.is_duplicate_of,
            excluded_from_timeseries=result.excluded_from_timeseries,
        )
    log.info(
        "signal_validated",
        signal_id=signal_id,
        group_size=len(group),
        is_duplicate_of=next(r.is_duplicate_of for r in results if r.signal_id == signal_id),
    )
    return next(r for r in results if r.signal_id == signal_id)
