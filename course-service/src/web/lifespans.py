from contextlib import asynccontextmanager

import httpx

from src.core.artifacts import ArtifactClient
from src.core.cache import connect
from src.db.store import database


@asynccontextmanager
async def lifespan_service_router(_app):
    yield


@asynccontextmanager
async def lifespan_app(app):
    cfg = app.state.settings
    app.state.redis = connect(cfg.redis_url)
    engine, app.state.sessions = database(cfg.database_url)
    try:
        async with httpx.AsyncClient(timeout=cfg.http_timeout, trust_env=False) as http:
            app.state.artifacts = ArtifactClient(http, cfg)
            yield
    finally:
        await engine.dispose()
        if app.state.redis is not None:
            await app.state.redis.aclose()
