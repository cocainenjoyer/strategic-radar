"""Админ-эндпоинты (docs/API.md, раздел «Админка»)."""

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.layer2_extract.usage import usage_summary

router = APIRouter(prefix="/api/admin", tags=["admin"])


class UsageRow(BaseModel):
    operation: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    avg_latency_sec: float | None
    has_estimates: bool  # true — среди записей есть оценки, а не только данные API
    errors: int


class UsageResponse(BaseModel):
    days: int
    items: list[UsageRow]
    total_tokens: int


@router.get("/llm-usage", response_model=UsageResponse)
async def llm_usage(days: int = Query(default=7, ge=1, le=365)) -> UsageResponse:
    rows = await usage_summary(days=days)
    items = [UsageRow(**row) for row in rows]
    return UsageResponse(
        days=days,
        items=items,
        total_tokens=sum(r.total_tokens for r in items),
    )
