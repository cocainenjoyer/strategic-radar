"""Хранение стратегических досье (таблица strategic_briefings)."""

import json
from typing import Any

import structlog
from sqlalchemy import text

from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()

_INSERT = text(
    """
    INSERT INTO strategic_briefings
      (theme_slug, trend_score, trend_strength, business_impact,
       structural_break_score, addressing, persistence, duration,
       source_agreement, strategic_relevance, mann_kendall_p, sen_slope,
       duration_months, related_b_goals, narrative, time_series_snapshot)
    VALUES
      (:theme_slug, :trend_score, :trend_strength, :business_impact,
       :structural_break_score, :addressing, :persistence, :duration,
       :source_agreement, :strategic_relevance, :mann_kendall_p, :sen_slope,
       :duration_months, :related_b_goals, :narrative, :time_series_snapshot)
    RETURNING id
    """
)

_RECENT_FOR_THEME = text(
    """
    SELECT count(*) FROM strategic_briefings
    WHERE theme_slug = :theme_slug
      AND created_at >= NOW() - make_interval(days => :cooldown_days)
    """
)

_LIST_WHERE = """
    WHERE (CAST(:theme AS VARCHAR) IS NULL OR theme_slug = CAST(:theme AS VARCHAR))
      AND (CAST(:min_score AS FLOAT) IS NULL OR trend_score >= CAST(:min_score AS FLOAT))
"""

_LIST = text(
    f"""
    SELECT id, theme_slug, trend_score, trend_strength, business_impact,
           sen_slope, duration_months, related_b_goals, narrative,
           created_at, status
    FROM strategic_briefings
    {_LIST_WHERE}
    ORDER BY created_at DESC
    LIMIT :limit OFFSET :offset
    """
)

_LIST_COUNT = text(f"SELECT count(*) FROM strategic_briefings {_LIST_WHERE}")

_GET = text("SELECT * FROM strategic_briefings WHERE id = :id")

_SET_STATUS = text("UPDATE strategic_briefings SET status = :status WHERE id = :id")

_INSERT_FEEDBACK = text(
    """
    INSERT INTO feedback (entity_type, entity_id, action, comment)
    VALUES ('briefing', :entity_id, :action, :comment)
    """
)


async def has_recent_briefing(theme_slug: str, cooldown_days: int) -> bool:
    async with postgres_client.engine.connect() as conn:
        count = (
            await conn.execute(
                _RECENT_FOR_THEME,
                {"theme_slug": theme_slug, "cooldown_days": cooldown_days},
            )
        ).scalar_one()
    return bool(count)


async def save_briefing(
    theme_slug: str,
    score_fields: dict[str, Any],
    related_b_goals: list[dict[str, Any]],
    narrative: dict[str, Any],
    snapshot: dict[str, Any],
) -> str:
    params = {
        "theme_slug": theme_slug,
        **score_fields,
        "related_b_goals": json.dumps(related_b_goals, ensure_ascii=False, default=str),
        "narrative": json.dumps(narrative, ensure_ascii=False),
        "time_series_snapshot": json.dumps(snapshot, ensure_ascii=False),
    }
    async with postgres_client.engine.begin() as conn:
        row = (await conn.execute(_INSERT, params)).first()
    briefing_id = str(row[0]) if row else ""
    log.info("briefing_saved", id=briefing_id, theme=theme_slug)
    return briefing_id


async def list_briefings(
    limit: int,
    offset: int,
    theme: str | None = None,
    min_score: float | None = None,
) -> tuple[list[dict[str, Any]], int]:
    params = {"limit": limit, "offset": offset, "theme": theme, "min_score": min_score}
    async with postgres_client.engine.connect() as conn:
        rows = (await conn.execute(_LIST, params)).mappings().all()
        total = (await conn.execute(_LIST_COUNT, params)).scalar_one()
    return [dict(r) for r in rows], int(total)


async def get_briefing(briefing_id: str) -> dict[str, Any] | None:
    async with postgres_client.engine.connect() as conn:
        row = (await conn.execute(_GET, {"id": briefing_id})).mappings().first()
    return dict(row) if row else None


async def add_feedback(briefing_id: str, action: str, comment: str | None) -> bool:
    status_by_action = {
        "useful": "useful",
        "not_useful": "not_useful",
        "acted_on": "useful",
        "ignore": "ignored",
    }
    async with postgres_client.engine.begin() as conn:
        updated = (
            await conn.execute(
                _SET_STATUS, {"id": briefing_id, "status": status_by_action[action]}
            )
        ).rowcount
        if not updated:
            return False
        await conn.execute(
            _INSERT_FEEDBACK,
            {"entity_id": briefing_id, "action": action, "comment": comment},
        )
    return True
