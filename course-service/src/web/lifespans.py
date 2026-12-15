from contextlib import asynccontextmanager

from src.core.artifact_probe import ArtifactProbe
from src.db.store import database


@asynccontextmanager
async def lifespan_service_router(_app):
    yield


@asynccontextmanager
async def lifespan_app(app):
    cfg = app.state.settings
    app.state.artifact_probe = ArtifactProbe(cfg)
    engine, app.state.sessions = database(cfg.database_url)
    try:
        yield
    finally:
        await engine.dispose()
