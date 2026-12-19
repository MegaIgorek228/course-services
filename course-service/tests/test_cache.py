import asyncio
import os
import sqlite3
import time
from contextlib import closing
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from redis import Redis
from redis.exceptions import ConnectionError
from src.core.cache import check_rate, read_card
from src.core.config import Settings, get_settings
from src.db.store import SqlRepository
from src.tasks import publish_batch, publish_outbox
from src.web.app import create_app
from src.web.security import token


@pytest.mark.asyncio
@pytest.mark.unit
async def test_offline():
    cfg = Settings(redis_url="", rate_limit=1)
    load = AsyncMock(return_value={"title": "Python"})
    for client in (None, AsyncMock()):
        if client is not None:
            client.eval.side_effect = ConnectionError()
            client.pipeline = lambda: (_ for _ in ()).throw(ConnectionError())
        await check_rate(client, "local", cfg)
        assert await read_card(client, "1", cfg, load) == (load.return_value, "BYPASS")
    assert load.await_count == 2


@pytest.mark.unit
def test_task_policy(monkeypatch):
    assert publish_outbox.max_retries == 3
    failed_publish = AsyncMock(side_effect=ConnectionError())
    monkeypatch.setattr("src.tasks.publish_batch", failed_publish)
    result = publish_outbox.apply(throw=False)
    assert result.failed()
    assert isinstance(result.result, ConnectionError)
    assert failed_publish.await_count == 4


@pytest.fixture
def redis_url():
    if url := os.getenv("TEST_REDIS_URL"):
        yield url
        return
    from testcontainers.community.redis import RedisContainer

    with RedisContainer("redis:7-alpine") as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6379)
        yield f"redis://{host}:{port}/0"


@pytest.mark.integration
def test_redis_workflow(redis_url, tmp_path, monkeypatch):
    file = tmp_path / "course.db"
    secret = uuid4().hex
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{file}")
    monkeypatch.setenv("JWT_SECRET", secret)
    monkeypatch.setenv("REDIS_URL", redis_url)
    get_settings.cache_clear()
    cfg = get_settings()
    cfg.rate_limit = 7
    cfg.cache_enabled = True
    cfg.cache_ttl = 60
    command.upgrade(Config("alembic.ini"), "head")
    admin = {
        "Authorization": "Bearer "
        + token(secret, uuid4(), "admin", int(time.time()) + 600),
        "Idempotency-Key": str(uuid4()),
    }
    sql = []
    original = SqlRepository.get

    async def counted(*args):
        sql.append(args[1])
        return await original(*args)

    monkeypatch.setattr(SqlRepository, "get", counted)
    try:
        with (
            TestClient(create_app(cfg, ()), client=(uuid4().hex, 5000)) as c,
            Redis.from_url(redis_url) as r,
        ):
            res = c.post(
                "/api/v1/courses",
                headers=admin,
                json={
                    "title": "Redis course",
                    "description": "Практический курс программирования на Python",
                    "teacher_id": str(uuid4()),
                },
            )
            assert res.status_code == 201
            cid = res.json()["id"]
            path = "/api/v1/courses/" + cid
            key = "course:card:" + cid
            cfg.cache_enabled = False
            for _ in range(2):
                assert c.get(path).headers["X-Cache"] == "BYPASS"
            assert sql == ["course", "course"]
            sql.clear()
            cfg.cache_enabled = True
            first = c.get(path)
            assert first.headers["X-Cache"] == "MISS"
            assert 0 < r.ttl(key) <= 60
            second = c.get(path)
            assert second.headers["X-Cache"] == "HIT"
            assert first.json() == second.json() == res.json()
            assert sql == ["course"]
            assert c.patch(path, headers=admin, json={"status": "ACTIVE"}).is_success
            assert not r.exists(key)
            assert c.get(path).json()["status"] == "ACTIVE"
            assert c.delete(path, headers=admin).status_code == 204
            assert not r.exists(key)
            assert c.get(path).status_code == 404
            assert c.get(path).status_code == 404
            assert c.get(path).status_code == 429
            assert asyncio.run(publish_batch(cfg)) == 3
            with closing(sqlite3.connect(file)) as db, db:
                ids = [row[0] for row in db.execute("SELECT id FROM outbox")]
                assert all(r.hexists("course:inbox", i) for i in ids)
                db.execute("UPDATE outbox SET published_at=NULL")
            assert asyncio.run(publish_batch(cfg)) == 3
            assert asyncio.run(publish_batch(cfg)) == 0
            assert r.hdel("course:inbox", *ids) == 3
    finally:
        get_settings.cache_clear()
