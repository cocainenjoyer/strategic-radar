"""Тесты discovery новых тем (T3.15) — чистая логика без hdbscan/сети."""

import numpy as np
import pytest

from app.layer4_analytics import topic_discovery
from app.layer4_analytics.topic_discovery import (
    UnclassifiedSignal,
    _normalize,
    _representatives,
    run_discovery,
)


class _FakeLLM:
    async def chat(self, prompt: str, **kwargs: object) -> str:
        return '{"slug": "x", "name": "X", "description": "d"}'


def test_normalize_unit_length() -> None:
    out = _normalize([[3.0, 4.0], [0.0, 2.0]])
    assert np.allclose(np.linalg.norm(out, axis=1), 1.0)


def test_representatives_nearest_to_centroid() -> None:
    # кластер вокруг (0,0) плюс один выброс — выброс не должен попасть в топ-2
    vectors = np.array([[0.0, 0.0], [0.1, 0.0], [0.0, 0.1], [10.0, 10.0]])
    members = np.array([0, 1, 2, 3])
    reps = _representatives(members, vectors, k=2)
    assert 3 not in reps
    assert set(reps) <= {0, 1, 2}


async def test_run_discovery_insufficient_data(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _few(_days: int) -> list[UnclassifiedSignal]:
        return [UnclassifiedSignal(signal_id="s1", text="что-то", date="2026-07-01")]

    monkeypatch.setattr(topic_discovery, "fetch_unclassified", _few)
    result = await run_discovery(_FakeLLM())
    assert result.candidates == []
    assert result.reason is not None
    assert "недостаточно данных" in result.reason
