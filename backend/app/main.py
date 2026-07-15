from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.admin import router as admin_router
from app.api.health import router as health_router
from app.api.strategic import router as strategic_router

# MVP: контур «Рассинхрон целей» отключён (решение 2026-07-15). Код детектора
# (layer4_analytics/sync_detector.py), API (api/sync.py) и страница
# (frontend SyncReport.tsx) сохранены — чтобы вернуть, раскомментируй импорт и
# include_router ниже, а также nav-пункт и маршрут во frontend/src/App.tsx.
# from app.api.sync import router as sync_router
from app.api.tactical import router as tactical_router
from app.config import settings
from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    scheduler = None
    if settings.scheduler_enabled:
        from app.layer1_ingest.scheduler import create_scheduler

        scheduler = create_scheduler()
        scheduler.start()
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    await neo4j_client.close()
    await postgres_client.close()


app = FastAPI(title="Strategic Radar", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins.split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
# app.include_router(sync_router)  # MVP: рассинхрон отключён (см. импорты выше)
app.include_router(tactical_router)
app.include_router(strategic_router)
app.include_router(admin_router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"service": "strategic-radar", "status": "ok"}
