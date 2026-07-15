"""Discovery новых тем через кластеризацию (T3.15, STRATEGIC_V2.md §1).

Гибридный режим к фиксированной онтологии тем: сигналы, которые LLM не смогла
уверенно отнести к seed-теме (theme_status='unclassified'), периодически
кластеризуются; для плотных кластеров LLM предлагает название темы-кандидата.
Кандидаты уходят на РУЧНОЕ подтверждение (human-in-the-loop) — без него легко
наплодить мусорных тем.

Процедура тяжёлая и осмысленна только на объёме (≥ ~200 unclassified сигналов);
на малых данных возвращает пустой результат с причиной. HDBSCAN — опциональная
зависимость (extra 'discovery'), импортируется лениво.
"""

import json
import re
from datetime import date
from pathlib import Path

import numpy as np
import structlog
from pydantic import BaseModel

from app.layer2_extract.embeddings import Embedder, default_embedder
from app.layer2_extract.gigachat_client import LLMClient
from app.layer3_graph.neo4j_client import neo4j_client

log = structlog.get_logger()

NAME_PROMPT_FILE = (
    Path(__file__).parents[3] / "data" / "seed" / "prompts" / "topic_name.md"
)

# Параметры из STRATEGIC_V2.md §1 (калибруются на данных).
LOOKBACK_DAYS = 90
MIN_SIGNALS_FOR_DISCOVERY = 200
MIN_CLUSTER_SIZE = 20
MIN_SAMPLES = 5
MIN_CLUSTER_FOR_CANDIDATE = 30
REPRESENTATIVES = 25
NAME_TEMPERATURE = 0.2


class UnclassifiedSignal(BaseModel):
    signal_id: str
    text: str
    date: str


class ThemeCandidate(BaseModel):
    cluster_id: int
    slug: str
    name: str
    description: str
    sample_size: int
    sample_titles: list[str]
    signal_ids: list[str]


class DiscoveryResult(BaseModel):
    candidates: list[ThemeCandidate]
    total_unclassified: int
    reason: str | None = None  # заполнено, если discovery не запускалась


_FETCH_UNCLASSIFIED = """
MATCH (sig:Signal)
WHERE sig.theme_status = 'unclassified'
  AND sig.date >= date($since)
RETURN sig.signal_id AS signal_id,
       coalesce(sig.raw_snippet, '') AS text,
       toString(sig.date) AS date
ORDER BY sig.date DESC
"""


async def fetch_unclassified(lookback_days: int = LOOKBACK_DAYS) -> list[UnclassifiedSignal]:
    since = date.today().toordinal() - lookback_days
    rows = await neo4j_client.execute_read(
        _FETCH_UNCLASSIFIED, since=date.fromordinal(since).isoformat()
    )
    return [UnclassifiedSignal(**r) for r in rows if r["text"].strip()]


def _normalize(vectors: list[list[float]]) -> np.ndarray:
    mat = np.asarray(vectors, dtype=np.float64)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return mat / norms


def cluster_labels(
    vectors: np.ndarray,
    min_cluster_size: int = MIN_CLUSTER_SIZE,
    min_samples: int = MIN_SAMPLES,
) -> np.ndarray:
    """HDBSCAN по нормированным векторам (евклид на L2-норме ≈ косинус).

    Лениво импортирует hdbscan — extra 'discovery'. Шум помечается меткой -1.
    """
    try:
        import hdbscan
    except ImportError as exc:
        raise RuntimeError(
            "hdbscan не установлен — uv pip install -e '.[discovery]'"
        ) from exc

    clusterer = hdbscan.HDBSCAN(
        min_cluster_size=min_cluster_size,
        min_samples=min_samples,
        metric="euclidean",
    )
    labels: np.ndarray = clusterer.fit_predict(vectors)
    return labels


def _representatives(members: np.ndarray, vectors: np.ndarray, k: int) -> list[int]:
    """Индексы k представителей, ближайших к центроиду кластера."""
    centroid = vectors[members].mean(axis=0)
    dists = np.linalg.norm(vectors[members] - centroid, axis=1)
    order = np.argsort(dists)[:k]
    return [int(members[i]) for i in order]


def _strip_json(text: str) -> str:
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    return match.group(1) if match else text.strip()


async def name_cluster(sample_texts: list[str], llm: LLMClient) -> dict[str, str]:
    prompt = NAME_PROMPT_FILE.read_text().replace(
        "{{REPRESENTATIVES}}",
        "\n".join(f"- {t}" for t in sample_texts),
    )
    response = await llm.chat(
        prompt, temperature=NAME_TEMPERATURE, operation="topic_name"
    )
    data = json.loads(_strip_json(response))
    return {
        "slug": str(data.get("slug", "unnamed")),
        "name": str(data.get("name", "Без названия")),
        "description": str(data.get("description", "")),
    }


async def run_discovery(
    llm: LLMClient,
    lookback_days: int = LOOKBACK_DAYS,
    embedder: Embedder | None = None,
) -> DiscoveryResult:
    """Полный проход: unclassified → эмбеддинги → кластеры → имена-кандидаты."""
    signals = await fetch_unclassified(lookback_days)
    if len(signals) < MIN_SIGNALS_FOR_DISCOVERY:
        reason = (
            f"недостаточно данных: {len(signals)} unclassified-сигналов "
            f"< {MIN_SIGNALS_FOR_DISCOVERY}"
        )
        log.info("discovery_skipped", reason=reason)
        return DiscoveryResult(
            candidates=[], total_unclassified=len(signals), reason=reason
        )

    embedder = embedder or default_embedder()
    vectors = _normalize(await embedder.embed([s.text for s in signals]))
    labels = cluster_labels(vectors)

    candidates: list[ThemeCandidate] = []
    for label in sorted(set(int(x) for x in labels) - {-1}):
        members = np.where(labels == label)[0]
        if len(members) < MIN_CLUSTER_FOR_CANDIDATE:
            continue
        rep_idx = _representatives(members, vectors, REPRESENTATIVES)
        rep_texts = [signals[i].text for i in rep_idx]
        try:
            named = await name_cluster(rep_texts, llm)
        except Exception as exc:  # noqa: BLE001 — один кластер не роняет проход
            log.warning("cluster_naming_failed", cluster=label, error=str(exc))
            continue
        candidates.append(
            ThemeCandidate(
                cluster_id=int(label),
                slug=named["slug"],
                name=named["name"],
                description=named["description"],
                sample_size=len(members),
                sample_titles=rep_texts[:5],
                signal_ids=[signals[int(i)].signal_id for i in members],
            )
        )
    log.info(
        "discovery_done",
        unclassified=len(signals),
        clusters=len(set(int(x) for x in labels) - {-1}),
        candidates=len(candidates),
    )
    return DiscoveryResult(candidates=candidates, total_unclassified=len(signals))
