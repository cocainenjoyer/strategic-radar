from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client

router = APIRouter()


class HealthReport(BaseModel):
    status: str
    neo4j: str
    postgres: str
    version: str = "0.1.0"


async def _check(verify: Callable[[], Awaitable[None]]) -> str:
    try:
        await verify()
    except Exception as exc:  # noqa: BLE001 — health не должен падать 500-й
        return f"error: {type(exc).__name__}: {exc}"
    return "ok"


@router.get("/health", response_model=HealthReport)
async def health(response: Response) -> HealthReport:
    neo4j_status = await _check(neo4j_client.verify_connectivity)
    postgres_status = await _check(postgres_client.verify_connectivity)
    all_ok = neo4j_status == "ok" and postgres_status == "ok"
    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthReport(
        status="ok" if all_ok else "degraded",
        neo4j=neo4j_status,
        postgres=postgres_status,
    )
