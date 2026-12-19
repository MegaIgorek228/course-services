"""Lab defense smoke: drive the real service and its test upstream over HTTP."""

import contextlib
import hmac
import json
import os
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
import yaml
from alembic import command
from alembic.config import Config
from src.core.config import get_settings
from src.web.security import token


@contextlib.contextmanager
def server(app, env, ready):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            app,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as process:
        try:
            with httpx.Client(base_url=url, trust_env=False, timeout=1) as client:
                for _ in range(160):
                    assert process.poll() is None, "test server stopped during startup"
                    try:
                        if client.get(ready).status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    raise AssertionError("test server startup timed out")
                yield client
        finally:
            process.terminate()
            process.wait(timeout=10)


@pytest.mark.system
def test_all_contract_routes_over_http(tmp_path, monkeypatch):
    subject, jwt, signing = str(uuid4()), uuid4().hex, uuid4().hex
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'wire.db'}")
    monkeypatch.setenv("JWT_SECRET", jwt)
    monkeypatch.setenv("WEBHOOK_SECRET", signing)
    get_settings.cache_clear()
    try:
        command.upgrade(Config("alembic.ini"), "head")
        with server("examples.unstable:app", os.environ.copy(), "/") as upstream:
            env = dict(os.environ, ARTIFACTS_ORIGIN=str(upstream.base_url))
            with server("src.main:app", env, "/service") as client:
                exercise(client, subject, jwt, signing)
    finally:
        get_settings.cache_clear()


def exercise(client, subject, jwt, signing, verify_cache=False):
    calls = set()
    cache = []
    admin, teacher, student = (
        {"Authorization": "Bearer " + token(jwt, subject, role, int(time.time()) + 600)}
        for role in ("admin", "professor", "student")
    )

    def hit(method, path, status, role=None, body=None, **ids):
        hdr = dict(role or {})
        if method == "post":
            hdr["Idempotency-Key"] = str(uuid4())
        res = client.request(
            method, "/api/v1" + path.format(**ids), headers=hdr, json=body
        )
        assert res.status_code == status, (method, path, res.text)
        assert res.headers["X-Request-ID"]
        if verify_cache and method == "get" and path == "/courses/{id}":
            cache.append(res.headers["X-Cache"])
        calls.add((method, path))
        return res.json() if res.content else None

    cid = hit(
        "post",
        "/courses",
        201,
        admin,
        {
            "title": "Python demo",
            "description": "Практический курс программирования на Python",
            "teacher_id": subject,
        },
    )["id"]
    hit("get", "/courses", 200)
    hit("get", "/courses/{id}", 200, id=cid)
    if verify_cache:
        hit("get", "/courses/{id}", 200, id=cid)
    hit("patch", "/courses/{id}", 200, teacher, {"status": "ACTIVE"}, id=cid)
    if verify_cache:
        assert hit("get", "/courses/{id}", 200, id=cid)["status"] == "ACTIVE"
        assert cache == ["MISS", "HIT", "MISS"], cache
    data = {
        "title": "Demo",
        "course_id": cid,
        "attempts_limit": 3,
        "date_start": str(datetime.now(UTC).date() - timedelta(days=1)),
        "date_end": str(datetime.now(UTC).date() + timedelta(days=1)),
    }
    aid = hit("post", "/assignments", 201, teacher, data)["id"]
    hit("get", "/assignments", 200)
    hit("get", "/assignments/{id}", 200, id=aid)
    hit("patch", "/assignments/{id}", 200, teacher, {"title": "Demo 2"}, id=aid)
    sid = hit(
        "post",
        "/submissions",
        201,
        student,
        {"assignment_id": aid, "repository_url": "https://example.test/edu"},
    )["id"]
    hit("get", "/submissions/{id}", 200, student, id=sid)
    review = {"type": "MANUAL", "status": "PASSED", "mark": 8.0}
    hit("post", "/submissions/{id}/review", 201, teacher, review, id=sid)
    hit("get", "/submissions/{id}/review", 200, student, id=sid)
    hit("patch", "/submissions/{id}/review", 200, teacher, {"mark": 9}, id=sid)
    url = "https://example.test/artifact.zip"
    raw = json.dumps({"submission_id": sid, "artifacts_url": url}).encode()
    stamp, event = str(int(time.time())), str(uuid4())
    mac = hmac.digest(
        signing.encode(), f"{stamp}.{event}.".encode() + raw, "sha256"
    ).hex()
    hdr = {
        "X-Event-ID": event,
        "X-Timestamp": stamp,
        "X-Signature": mac,
        "Content-Type": "application/json",
    }
    for _ in range(2):
        resp = client.post("/api/v1/webhooks/artifacts", headers=hdr, content=raw)
        assert resp.status_code == 200, resp.text
    assert hit("get", "/submissions/{id}/artifacts", 200, teacher, id=sid) == [url]
    hit("delete", "/assignments/{id}", 204, teacher, id=aid)
    hit("delete", "/courses/{id}", 204, admin, id=cid)
    with open("openapi.yaml", encoding="utf-8") as file:
        paths = yaml.safe_load(file)["paths"]
    verbs = {"get", "post", "put", "patch", "delete"}
    declared = {
        (v, path.removeprefix("/api/v1"))
        for path, methods in paths.items()
        for v in methods
        if v in verbs
    }
    assert len(calls) == 16 and calls == declared
    return cid
