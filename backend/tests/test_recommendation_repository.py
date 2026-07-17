"""Интеграционный тест идемпотентности save_recommendation (T4, 2026-07-17).

Ключ дедупа — (signal_id, goal_id, competitor), не просто (signal_id, goal_id):
один сигнал может упоминать несколько конкурентов, угрожающих одной и той же
нашей цели (например, несколько банков одновременно вышли в новый сегмент) —
такие карточки должны сосуществовать, а не схлопываться в одну.
"""

from collections.abc import AsyncIterator
from datetime import date

import pytest
from sqlalchemy import text

from app.layer3_graph.postgres_client import postgres_client
from app.layer4_analytics.tactical_scorer import ScoredThreat
from app.layer5_recommend.recommender import Recommendation, Variant
from app.layer5_recommend.repository import save_recommendation

SIGNAL_ID = "test-repo-signal-0001"
GOAL_ID = 9_200_000


def _threat(competitor: str, score: float = 0.7) -> ScoredThreat:
    return ScoredThreat(
        signal_id=SIGNAL_ID,
        signal_type="strategy_announcement",
        signal_date=date(2026, 7, 10),
        raw_snippet="тест дедупа рекомендаций",
        source_url="https://x/test-repo",
        competitor=competitor,
        competitor_product="тест продукт",
        competitor_value=None,
        our_product="тест наш продукт",
        our_value=None,
        polarity=None,
        goal_id=GOAL_ID,
        goal_name="тест цель",
        goal_level="B-1",
        impact=0.5,
        freshness=1.0,
        credibility=0.8,
        proximity=0.625,
        score=score,
        passed_threshold=True,
        stale=False,
        portfolio=None,
    )


def _recommendation(headline: str) -> Recommendation:
    return Recommendation(
        headline=headline,
        variants=[Variant(label="тест", description="тест", pros="тест", cons="тест")],
    )


@pytest.fixture
async def cleanup() -> AsyncIterator[None]:
    yield
    async with postgres_client.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM recommendations WHERE signal_id = :sig"), {"sig": SIGNAL_ID}
        )


async def test_same_competitor_replaces_not_duplicates(cleanup: None) -> None:
    await save_recommendation(_threat("Банк А", score=0.6), _recommendation("v1"))
    await save_recommendation(_threat("Банк А", score=0.75), _recommendation("v2"))

    async with postgres_client.engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT headline, score FROM recommendations WHERE signal_id = :sig"),
                {"sig": SIGNAL_ID},
            )
        ).all()
    assert len(rows) == 1
    assert rows[0][0] == "v2"  # переоценка того же конкурента заменяет карточку


async def test_different_competitors_same_signal_and_goal_coexist(cleanup: None) -> None:
    """Регрессия найденного бага: 4 банка (Сбербанк, ВТБ, ДОМ.РФ, ПСБ) вышли в
    один и тот же продуктовый сегмент в одной новости — раньше ключ дедупа
    (signal_id, goal_id) без competitor схлопывал все карточки в одну."""
    await save_recommendation(_threat("Сбербанк"), _recommendation("сбер"))
    await save_recommendation(_threat("ВТБ"), _recommendation("втб"))
    await save_recommendation(_threat("ДОМ.РФ"), _recommendation("домрф"))

    async with postgres_client.engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT headline FROM recommendations WHERE signal_id = :sig"),
                {"sig": SIGNAL_ID},
            )
        ).all()
    assert {r[0] for r in rows} == {"сбер", "втб", "домрф"}
