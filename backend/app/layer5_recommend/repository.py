"""Хранение рекомендаций в PostgreSQL (таблица recommendations)."""

import json
from typing import Any

import structlog
from sqlalchemy import text

from app.layer3_graph.postgres_client import postgres_client
from app.layer4_analytics.tactical_scorer import ScoredThreat
from app.layer5_recommend.recommender import Recommendation

log = structlog.get_logger()

# Идемпотентность: одна карточка на тройку (сигнал, цель, конкурент) — НЕ
# просто (сигнал, цель): один сигнал может упоминать несколько конкурентов,
# угрожающих одной и той же нашей цели (например, 4 банка одновременно вышли
# в новый ипотечный сегмент) — без competitor в ключе такие карточки
# схлопывались бы в одну, теряя 3 из 4 реальных находок. Пересчёт ТОГО ЖЕ
# конкурента на том же сигнале (переобработка документа) по-прежнему
# заменяет карточку, а не плодит дубль.
_DELETE_PRIOR = text(
    """
    DELETE FROM recommendations
    WHERE signal_id = :signal_id AND goal_id = :goal_id
      AND raw_context::jsonb->>'competitor' = :competitor
    """
)

_INSERT = text(
    """
    INSERT INTO recommendations
      (signal_id, goal_id, score, impact, freshness, credibility, proximity,
       portfolio_effect, headline, variants, raw_context)
    VALUES
      (:signal_id, :goal_id, :score, :impact, :freshness, :credibility, :proximity,
       :portfolio_effect, :headline, :variants, :raw_context)
    RETURNING id
    """
)


async def save_recommendation(threat: ScoredThreat, recommendation: Recommendation) -> str:
    params = {
        "signal_id": threat.signal_id,
        "goal_id": str(threat.goal_id),
        "score": threat.score,
        "impact": threat.impact,
        "freshness": threat.freshness,
        "credibility": threat.credibility,
        "proximity": threat.proximity,
        "portfolio_effect": threat.portfolio.net_effect if threat.portfolio else None,
        "headline": recommendation.headline,
        "variants": json.dumps(
            [v.model_dump() for v in recommendation.variants], ensure_ascii=False
        ),
        # Полный контекст: трассируемость и детали карточки без походов в граф
        "raw_context": threat.model_dump_json(),
    }
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            _DELETE_PRIOR,
            {
                "signal_id": params["signal_id"],
                "goal_id": params["goal_id"],
                "competitor": threat.competitor,
            },
        )
        row = (await conn.execute(_INSERT, params)).first()
    rec_id = str(row[0]) if row else ""
    log.info("recommendation_saved", id=rec_id, signal_id=threat.signal_id, score=threat.score)
    return rec_id


# CAST — asyncpg не выводит типы NULL-параметров в "IS NULL OR"
_FEED_WHERE = """
    WHERE (CAST(:min_score AS FLOAT) IS NULL OR score >= CAST(:min_score AS FLOAT))
      AND (CAST(:goal_id AS VARCHAR) IS NULL OR goal_id = CAST(:goal_id AS VARCHAR))
      AND (CAST(:status AS VARCHAR) IS NULL OR status = CAST(:status AS VARCHAR))
      AND (CAST(:competitor AS TEXT) IS NULL
           OR raw_context::jsonb->>'competitor' = CAST(:competitor AS TEXT))
"""

_FEED = text(
    f"""
    SELECT id, signal_id, created_at, headline, score, status, raw_context
    FROM recommendations
    {_FEED_WHERE}
    ORDER BY created_at DESC
    LIMIT :limit OFFSET :offset
    """
)

_FEED_COUNT = text(f"SELECT count(*) FROM recommendations {_FEED_WHERE}")

_GET = text("SELECT * FROM recommendations WHERE id = :id")

_SET_STATUS = text("UPDATE recommendations SET status = :status WHERE id = :id")

_INSERT_FEEDBACK = text(
    """
    INSERT INTO feedback (entity_type, entity_id, action, comment)
    VALUES ('recommendation', :entity_id, :action, :comment)
    """
)


async def list_recommendations(
    limit: int,
    offset: int,
    min_score: float | None = None,
    goal_id: str | None = None,
    status: str | None = None,
    competitor: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    params = {
        "limit": limit,
        "offset": offset,
        "min_score": min_score,
        "goal_id": goal_id,
        "status": status,
        "competitor": competitor,
    }
    async with postgres_client.engine.connect() as conn:
        rows = (await conn.execute(_FEED, params)).mappings().all()
        total = (await conn.execute(_FEED_COUNT, params)).scalar_one()
    return [dict(r) for r in rows], int(total)


async def get_recommendation(rec_id: str) -> dict[str, Any] | None:
    async with postgres_client.engine.connect() as conn:
        row = (await conn.execute(_GET, {"id": rec_id})).mappings().first()
    return dict(row) if row else None


async def add_feedback(rec_id: str, action: str, comment: str | None) -> bool:
    """Пишет feedback и синхронизирует статус карточки. False — нет такой карточки."""
    status_by_action = {
        "useful": "useful",
        "not_useful": "not_useful",
        "acted_on": "useful",
        "ignore": "ignored",
    }
    async with postgres_client.engine.begin() as conn:
        updated = (
            await conn.execute(_SET_STATUS, {"id": rec_id, "status": status_by_action[action]})
        ).rowcount
        if not updated:
            return False
        await conn.execute(
            _INSERT_FEEDBACK, {"entity_id": rec_id, "action": action, "comment": comment}
        )
    return True
