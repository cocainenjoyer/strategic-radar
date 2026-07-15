"""REST API стратегического контура (T3.9). Контракт — docs/API.md."""

import json
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer4_analytics.strategic_runner import load_themes
from app.layer5_recommend import briefing_repository

router = APIRouter(prefix="/api/strategic", tags=["strategic"])


class ThemeRef(BaseModel):
    slug: str
    name: str


class BriefingPreview(BaseModel):
    id: str
    created_at: datetime
    theme: ThemeRef
    trend_score: float
    trend_strength: float | None
    business_impact: float | None
    duration_months: int | None
    sen_slope: float | None
    related_b_goal_names: list[str]
    headline: str | None
    status: str


class BriefingsResponse(BaseModel):
    items: list[BriefingPreview]
    total: int


class ScoreBreakdown(BaseModel):
    persistence: float | None
    duration: float | None
    source_agreement: float | None
    strategic_relevance: float | None
    structural_break_score: float | None


class SourceAgreementDetail(BaseModel):
    source_type: str
    trend: str
    p_value: float | None


class TrendStats(BaseModel):
    mann_kendall_p: float | None
    sen_slope: float | None
    duration_months: int | None
    source_agreement_details: list[SourceAgreementDetail]


class TimeSeriesOut(BaseModel):
    labels: list[str]
    values: list[float]
    unit: str


class RelatedSignal(BaseModel):
    signal_id: str
    date: str
    raw_snippet: str | None
    source_url: str | None


class BriefingDetails(BaseModel):
    id: str
    created_at: datetime
    theme: ThemeRef
    trend_score: float
    trend_strength: float | None
    business_impact: float | None
    addressing: str | None
    score_breakdown: ScoreBreakdown
    trend_stats: TrendStats
    narrative: dict[str, Any]
    time_series: TimeSeriesOut
    related_signals: list[RelatedSignal]
    related_b_goals: list[dict[str, Any]]
    status: str


class FeedbackBody(BaseModel):
    action: Literal["useful", "not_useful", "acted_on", "ignore"]
    comment: str | None = None


def _theme_names() -> dict[str, str]:
    return {t["slug"]: t["name"] for t in load_themes()}


def _jsonb(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


_RELATED_SIGNALS = """
MATCH (sig:Signal)-[:BELONGS_TO_THEME]->(:MarketTheme {slug: $slug})
RETURN sig.signal_id AS signal_id, toString(sig.date) AS date,
       sig.raw_snippet AS raw_snippet, sig.source_url AS source_url
ORDER BY sig.date DESC LIMIT 20
"""


@router.get("/briefings", response_model=BriefingsResponse)
async def briefings(
    limit: int = Query(default=10, le=100),
    offset: int = Query(default=0, ge=0),
    theme: str | None = None,
    min_score: float | None = None,
) -> BriefingsResponse:
    rows, total = await briefing_repository.list_briefings(
        limit=limit, offset=offset, theme=theme, min_score=min_score
    )
    names = _theme_names()
    items = []
    for row in rows:
        narrative = _jsonb(row["narrative"]) or {}
        related = _jsonb(row["related_b_goals"]) or []
        items.append(
            BriefingPreview(
                id=str(row["id"]),
                created_at=row["created_at"],
                theme=ThemeRef(
                    slug=row["theme_slug"],
                    name=names.get(row["theme_slug"], row["theme_slug"]),
                ),
                trend_score=row["trend_score"],
                trend_strength=row["trend_strength"],
                business_impact=row["business_impact"],
                duration_months=row["duration_months"],
                sen_slope=row["sen_slope"],
                related_b_goal_names=[g.get("name") for g in related if g.get("name")],
                headline=narrative.get("headline"),
                status=row["status"],
            )
        )
    return BriefingsResponse(items=items, total=total)


@router.get("/{briefing_id}", response_model=BriefingDetails)
async def briefing_details(briefing_id: str) -> BriefingDetails:
    row = await briefing_repository.get_briefing(briefing_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Досье не найдено")
    names = _theme_names()
    snapshot = _jsonb(row["time_series_snapshot"]) or {}
    signals = await neo4j_client.execute_read(_RELATED_SIGNALS, slug=row["theme_slug"])
    return BriefingDetails(
        id=str(row["id"]),
        created_at=row["created_at"],
        theme=ThemeRef(
            slug=row["theme_slug"], name=names.get(row["theme_slug"], row["theme_slug"])
        ),
        trend_score=row["trend_score"],
        trend_strength=row["trend_strength"],
        business_impact=row["business_impact"],
        addressing=row["addressing"],
        score_breakdown=ScoreBreakdown(
            persistence=row["persistence"],
            duration=row["duration"],
            source_agreement=row["source_agreement"],
            strategic_relevance=row["strategic_relevance"],
            structural_break_score=row["structural_break_score"],
        ),
        trend_stats=TrendStats(
            mann_kendall_p=row["mann_kendall_p"],
            sen_slope=row["sen_slope"],
            duration_months=row["duration_months"],
            source_agreement_details=[
                SourceAgreementDetail(**st) for st in snapshot.get("source_trends", [])
            ],
        ),
        narrative=_jsonb(row["narrative"]) or {},
        time_series=TimeSeriesOut(
            labels=snapshot.get("labels", []),
            values=snapshot.get("values", []),
            unit=snapshot.get("unit", "mentions per month"),
        ),
        related_signals=[RelatedSignal(**s) for s in signals],
        related_b_goals=_jsonb(row["related_b_goals"]) or [],
        status=row["status"],
    )


@router.post("/{briefing_id}/feedback", status_code=204)
async def briefing_feedback(briefing_id: str, body: FeedbackBody) -> Response:
    found = await briefing_repository.add_feedback(briefing_id, body.action, body.comment)
    if not found:
        raise HTTPException(status_code=404, detail="Досье не найдено")
    return Response(status_code=204)
