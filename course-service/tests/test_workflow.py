import hmac
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from src.core.config import get_settings
from src.web.app import create_app
from src.web.routers import service_router
from src.web.security import token


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-token")
    monkeypatch.setenv("WEBHOOK_SECRET", "test-hook")
    get_settings.cache_clear()
    app = create_app(get_settings(), (service_router,))
    with TestClient(app) as client:
        yield client
    get_settings.cache_clear()


def test_contract_lifecycle(live):
    c = live
    p = "/api/v1/"
    subject = uuid4()

    def headers(role, key=None):
        value = token("test-token", subject, role, int(time.time()) + 600)
        return {
            "Authorization": f"Bearer {value}",
            "Idempotency-Key": str(key or uuid4()),
        }

    admin, teacher, student = (
        headers(role) for role in ("admin", "professor", "student")
    )
    course = {"title": "Introduction to Python", "teacher_id": str(subject)}
    assert c.post(p + "courses", json=course).status_code == 401
    assert c.post(p + "courses", headers=student, json=course).status_code == 403
    resp = c.post(p + "courses", headers=admin, json=course)
    assert resp.status_code == 201, resp.text
    cid = resp.json()["id"]
    assert c.post(p + "courses", headers=admin, json=course).json() == resp.json()
    assert (
        c.post(
            p + "courses",
            headers=admin,
            json=dict(course, title="Another course title"),
        ).status_code
        == 409
    )
    assert c.get(p + "courses?limit=1").json()["pagination"]["total"] == 1
    assert c.get(p + "courses/" + cid).json()["status"] == "DRAFT"
    assert (
        c.patch(
            p + "courses/" + cid, headers=teacher, json={"status": "ACTIVE"}
        ).json()["status"]
        == "ACTIVE"
    )
    ass = {
        "title": "Lab",
        "course_id": cid,
        "attempts_limit": 3,
        "date_start": "2026-01-01",
        "date_end": "2026-12-31",
    }
    resp = c.post(p + "assignments", json=ass, headers=teacher)
    assert resp.status_code == 201, resp.text
    aid = resp.json()["id"]
    assert c.get(p + "assignments").json()["data"][0]["id"] == aid
    assert c.get(p + "assignments/" + aid).json()["course_id"] == cid
    assert (
        c.patch(
            p + "assignments/" + aid, headers=teacher, json={"date_end": "2025-01-01"}
        ).status_code
        == 422
    )
    assert (
        c.patch(
            p + "assignments/" + aid, headers=teacher, json={"title": "Lab 3"}
        ).json()["title"]
        == "Lab 3"
    )
    sub = {"assignment_id": aid, "repository_url": "https://example.test/repo"}
    resp = c.post(p + "submissions", headers=student, json=sub)
    assert resp.status_code == 201, resp.text
    sid = resp.json()["id"]
    subpath = p + "submissions/" + sid
    assert c.get(subpath).json()["status"] == "SUBMITTED"
    assert c.get(subpath + "/artifacts", headers=teacher).json() == []
    for _ in range(2):
        assert (
            c.post(p + "submissions", headers=headers("student"), json=sub).status_code
            == 201
        )
    assert (
        c.post(p + "submissions", headers=headers("student"), json=sub).status_code
        == 409
    )
    review = {"type": "MANUAL", "status": "PASSED", "mark": 8.0}
    assert c.post(subpath + "/review", headers=teacher, json=review).status_code == 201
    assert c.post(subpath + "/review", headers=teacher, json=review).status_code == 409
    assert c.get(subpath + "/review", headers=student).json()["mark"] == 8
    assert (
        c.patch(subpath + "/review", headers=teacher, json={"mark": 9}).json()["mark"]
        == 9
    )
    assert c.get(subpath).json()["review_id"]
    import json

    raw = json.dumps(
        {"submission_id": sid, "artifacts_url": "https://assets.test/lab.zip"}
    ).encode()
    event = uuid4()

    def signed(stamp):
        sig = hmac.digest(
            b"test-hook", f"{stamp}.{event}.".encode() + raw, "sha256"
        ).hex()
        return {
            "X-Event-ID": str(event),
            "X-Timestamp": str(stamp),
            "X-Signature": sig,
            "Content-Type": "application/json",
        }

    hook = p + "webhooks/artifacts"
    stamp = int(time.time())
    assert c.post(hook, headers=signed(stamp - 601), content=raw).status_code == 401
    assert (
        c.post(
            hook, headers=signed(stamp), content=raw.replace(b".zip", b".tar")
        ).status_code
        == 401
    )
    for _ in range(2):
        assert c.post(hook, headers=signed(stamp), content=raw).status_code == 200
    assert c.get(subpath + "/artifacts", headers=teacher).json() == []
    from unittest.mock import AsyncMock

    c.app.state.artifacts.verify = AsyncMock(return_value=True)
    assert c.get(subpath + "/artifacts", headers=teacher).json() == [
        "https://assets.test/lab.zip"
    ]
    c.app.state.artifacts.verify.assert_awaited_once()

    assert sum(row.event == "artifacts.ready" for row in c.app.state.store.tables["outbox"].values()) == 1
    assert c.delete(p + "assignments/" + aid, headers=teacher).status_code == 204
    assert c.get(subpath).status_code == 404
    assert c.delete(p + "courses/" + cid, headers=admin).status_code == 204
    rid = str(uuid4())
    resp = c.get(p + "courses/" + cid, headers={"X-Request-ID": rid})
    assert (
        resp.status_code == 404
        and resp.json()["request_id"] == resp.headers["X-Request-ID"] == rid
    )


@pytest.mark.asyncio
async def test_rolls_back_domain_record_and_outbox_together():
    from src.core.contracts import CourseCreate
    from src.core.memory import MemoryStore
    from src.core.usecases import Courses

    store = MemoryStore()
    actor = str(uuid4())
    course = CourseCreate(title="Transactional course", teacher_id=actor)
    with pytest.raises(RuntimeError, match="abort"):
        async with store.transaction() as uow:
            await Courses(uow).create("course", course, actor)
            raise RuntimeError("abort")
    assert not store.tables["course"] and not store.tables["outbox"]
    async with store.transaction() as uow:
        await Courses(uow).create("course", course, actor)
    assert len(store.tables["course"]) == len(store.tables["outbox"]) == 1
