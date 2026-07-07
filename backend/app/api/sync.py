"""REST API детектора рассинхрона (T1.7). Контракт — docs/API.md."""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.config import settings
from app.layer2_extract.embeddings import GigaChatEmbedder
from app.layer4_analytics.sync_detector import (
    DuplicateGoalPair,
    GoalConflict,
    OrphanGoal,
    find_conflicting_goals,
    find_duplicate_goals,
    find_orphan_goals,
)

router = APIRouter(prefix="/api/sync", tags=["sync"])


class OrphansResponse(BaseModel):
    items: list[OrphanGoal]
    total: int


class ConflictsResponse(BaseModel):
    items: list[GoalConflict]
    total: int


class DuplicatesResponse(BaseModel):
    items: list[DuplicateGoalPair]
    total: int


@router.get("/orphans", response_model=OrphansResponse)
async def get_orphans(
    level: str = Query(default="B-1"),
    min_weight: int | None = Query(default=None),
) -> OrphansResponse:
    parent_level = "B" if level == "B-1" else "B-1"
    items = await find_orphan_goals(
        child_level=level, parent_level=parent_level, min_weight=min_weight
    )
    return OrphansResponse(items=items, total=len(items))


@router.get("/conflicts", response_model=ConflictsResponse)
async def get_conflicts() -> ConflictsResponse:
    items = await find_conflicting_goals()
    return ConflictsResponse(items=items, total=len(items))


@router.get("/duplicates", response_model=DuplicatesResponse)
async def get_duplicates() -> DuplicatesResponse:
    # Эмбеддинги считаются на каждый запрос — на MVP объём целей маленький.
    # TODO: продуктовое решение — обсудить с командой: кэшировать результаты
    # и подключить LLM-арбитра (клиент GigaChat появится в T2.4).
    if not settings.gigachat_credentials:
        raise HTTPException(
            status_code=503,
            detail="GIGACHAT_CREDENTIALS не задан — поиск дублей требует эмбеддингов",
        )
    items = await find_duplicate_goals(GigaChatEmbedder())
    return DuplicatesResponse(items=items, total=len(items))
