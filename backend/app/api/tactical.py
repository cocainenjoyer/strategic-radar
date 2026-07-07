"""REST API тактического контура (T2.10). Контракт — docs/API.md."""

import json
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from app.layer5_recommend import repository

router = APIRouter(prefix="/api/tactical", tags=["tactical"])


def _score_class(score: float) -> str:
    if score >= 0.8:
        return "high"
    if score >= 0.6:
        return "medium"
    return "low"


class AffectedGoal(BaseModel):
    goal_id: int
    name: str | None
    level: str | None


class FeedItem(BaseModel):
    id: str
    signal_id: str
    created_at: datetime
    headline: str | None
    score: float
    score_class: str
    affected_goal: AffectedGoal
    competitor: str | None
    signal_type: str | None
    status: str


class FeedResponse(BaseModel):
    items: list[FeedItem]
    total: int


class ScoreBreakdown(BaseModel):
    impact: float | None
    freshness: float | None
    credibility: float | None
    proximity: float | None


class SignalDetails(BaseModel):
    type: str | None
    date: date | None
    raw_snippet: str | None
    source_url: str | None


class PortfolioOut(BaseModel):
    substitutes: list[str]
    net_effect: float
    verdict: str


class RecommendationDetails(BaseModel):
    id: str
    signal_id: str
    created_at: datetime
    headline: str | None
    score: float
    score_breakdown: ScoreBreakdown
    affected_goal: AffectedGoal
    signal_details: SignalDetails
    portfolio_analysis: PortfolioOut | None
    variants: list[dict[str, Any]]
    status: str


class FeedbackBody(BaseModel):
    action: Literal["useful", "not_useful", "acted_on", "ignore"]
    comment: str | None = None


def _context(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("raw_context")
    if isinstance(raw, str):
        parsed: dict[str, Any] = json.loads(raw)
        return parsed
    return raw or {}


def _affected_goal(context: dict[str, Any]) -> AffectedGoal:
    return AffectedGoal(
        goal_id=int(context.get("goal_id", 0)),
        name=context.get("goal_name"),
        level=context.get("goal_level"),
    )


@router.get("/feed", response_model=FeedResponse)
async def feed(
    limit: int = Query(default=20, le=100),
    offset: int = Query(default=0, ge=0),
    min_score: float | None = None,
    goal_id: str | None = None,
    competitor: str | None = None,
    status: str | None = None,
) -> FeedResponse:
    rows, total = await repository.list_recommendations(
        limit=limit,
        offset=offset,
        min_score=min_score,
        goal_id=goal_id,
        status=status,
        competitor=competitor,
    )
    items = []
    for row in rows:
        context = _context(row)
        items.append(
            FeedItem(
                id=str(row["id"]),
                signal_id=row["signal_id"],
                created_at=row["created_at"],
                headline=row["headline"],
                score=row["score"],
                score_class=_score_class(row["score"]),
                affected_goal=_affected_goal(context),
                competitor=context.get("competitor"),
                signal_type=context.get("signal_type"),
                status=row["status"],
            )
        )
    return FeedResponse(items=items, total=total)


@router.get("/{rec_id}", response_model=RecommendationDetails)
async def details(rec_id: str) -> RecommendationDetails:
    row = await repository.get_recommendation(rec_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Рекомендация не найдена")
    context = _context(row)
    variants = row["variants"]
    if isinstance(variants, str):
        variants = json.loads(variants)
    portfolio = context.get("portfolio")
    return RecommendationDetails(
        id=str(row["id"]),
        signal_id=row["signal_id"],
        created_at=row["created_at"],
        headline=row["headline"],
        score=row["score"],
        score_breakdown=ScoreBreakdown(
            impact=row["impact"],
            freshness=row["freshness"],
            credibility=row["credibility"],
            proximity=row["proximity"],
        ),
        affected_goal=_affected_goal(context),
        signal_details=SignalDetails(
            type=context.get("signal_type"),
            date=context.get("signal_date"),
            raw_snippet=context.get("raw_snippet"),
            source_url=context.get("source_url"),
        ),
        portfolio_analysis=PortfolioOut(**portfolio) if portfolio else None,
        variants=variants,
        status=row["status"],
    )


@router.post("/{rec_id}/feedback", status_code=204)
async def feedback(rec_id: str, body: FeedbackBody) -> Response:
    found = await repository.add_feedback(rec_id, body.action, body.comment)
    if not found:
        raise HTTPException(status_code=404, detail="Рекомендация не найдена")
    return Response(status_code=204)
