from contextlib import asynccontextmanager

from src.core.artifact_probe import ArtifactProbe
from src.core.memory import MemoryStore


@asynccontextmanager
async def lifespan_service_router(_app):
    yield


@asynccontextmanager
async def lifespan_app(app):
    app.state.store = MemoryStore()
    app.state.artifacts = ArtifactProbe(app.state.settings)
    yield
