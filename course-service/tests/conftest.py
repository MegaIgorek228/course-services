import pytest
from fastapi.testclient import TestClient
from src.core.config import get_settings
from src.web.app import create_app
from src.web.routers import service_router


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def app(settings):
    return create_app(settings, (service_router,))


@pytest.fixture
def app_client(app):
    return TestClient(app)


def pytest_report_collectionfinish(items):
    counts = dict.fromkeys(("unit", "integration", "system"), 0)
    for item in items:
        levels = [mark.name for mark in item.iter_markers() if mark.name in counts]
        if len(levels) != 1:
            raise pytest.UsageError(f"{item.nodeid}: use exactly one test level marker")
        counts[levels[0]] += 1
    return "Test levels: " + ", ".join(
        f"{key}={value}" for key, value in counts.items()
    )
