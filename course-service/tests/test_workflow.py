import hmac
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from src.core.config import get_settings
from src.web.app import create_app
from src.web.routers import service_router
from src.web.security import token


@pytest.fixture
def live(tmp_path, monkeypatch):
    file = tmp_path / "course.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{file}")
    monkeypatch.setenv("JWT_SECRET", "test-token")
    monkeypatch.setenv("WEBHOOK_SECRET", "test-hook")
    get_settings.cache_clear()
    command.upgrade(Config("alembic.ini"), "head")
    app = create_app(get_settings(), (service_router,))
    with TestClient(app) as client:
        yield client, file
    get_settings.cache_clear()


@pytest.mark.integration
def test_contract_lifecycle(live):
    c, file = live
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
    course = {
        "title": "Python",
        "description": "Практический курс программирования на Python",
        "teacher_id": str(subject),
    }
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
            json=dict(course, title="Java"),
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
        "date_start": str(datetime.now(UTC).date() - timedelta(days=1)),
        "date_end": str(datetime.now(UTC).date() + timedelta(days=1)),
    }
    resp = c.post(p + "assignments", json=ass, headers=teacher)
    assert resp.status_code == 201, resp.text
    aid = resp.json()["id"]
    assert c.get(p + "assignments").json()["data"][0]["id"] == aid
    assert c.get(p + "assignments/" + aid).json()["course_id"] == cid
    assert (
        c.patch(
            p + "assignments/" + aid, headers=teacher, json={"date_end": "1900-01-01"}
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
    assert c.get(subpath, headers=student).json()["status"] == "SUBMITTED"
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
    assert c.post(subpath + "/review", headers=teacher, json=review).status_code == 201
    assert (
        c.post(
            subpath + "/review", headers=headers("professor"), json=review
        ).status_code
        == 409
    )
    assert c.get(subpath + "/review", headers=student).json()["mark"] == 8
    assert (
        c.patch(subpath + "/review", headers=teacher, json={"mark": 9}).json()["mark"]
        == 9
    )
    assert c.get(subpath, headers=student).json()["review_id"]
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
    assert c.get(subpath + "/artifacts", headers=teacher).status_code == 503
    from unittest.mock import AsyncMock

    c.app.state.artifacts.verify = AsyncMock(return_value=True)
    assert c.get(subpath + "/artifacts", headers=teacher).json() == [
        "https://assets.test/lab.zip"
    ]
    c.app.state.artifacts.verify.assert_awaited_once()

    with closing(sqlite3.connect(file)) as db, db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM outbox WHERE event='artifacts.ready'"
            ).fetchone()[0]
            == 1
        )
    assert c.delete(p + "assignments/" + aid, headers=teacher).status_code == 204
    assert c.get(subpath, headers=student).status_code == 404
    assert c.delete(p + "courses/" + cid, headers=admin).status_code == 204
    rid = str(uuid4())
    resp = c.get(p + "courses/" + cid, headers={"X-Request-ID": rid})
    assert (
        resp.status_code == 404
        and resp.json()["request_id"] == resp.headers["X-Request-ID"] == rid
    )


@pytest.mark.integration
def test_migration_roundtrip(tmp_path, monkeypatch):
    file = tmp_path / "migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{file}")
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    for revision in ["head", "base", "head"]:
        (command.downgrade if revision == "base" else command.upgrade)(cfg, revision)
        with closing(sqlite3.connect(file)) as db, db:
            assert bool(
                db.execute(
                    "SELECT name FROM sqlite_master WHERE name='courses'"
                ).fetchone()
            ) == (revision == "head")
    command.check(cfg)
    get_settings.cache_clear()


@pytest.mark.asyncio
@pytest.mark.unit
async def test_rules_without_db():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.core.ports import Problem
    from src.core.usecases import Courses

    repo = AsyncMock()
    repo.get.return_value = None
    with pytest.raises(Problem) as e:
        await Courses(SimpleNamespace(repo=repo)).require("course", "missing")
    assert e.value.status == 404


@pytest.mark.integration
def test_concurrent_idempotent_creation(live):
    from concurrent.futures import ThreadPoolExecutor

    c, file = live
    subject = uuid4()
    key = str(uuid4())
    hdr = {
        "Authorization": "Bearer "
        + token("test-token", subject, "admin", int(time.time()) + 90),
        "Idempotency-Key": key,
    }

    def send(_):
        return c.post(
            "/api/v1/courses",
            headers=hdr,
            json={
                "title": "Concurrency",
                "description": "Практический курс программирования на Python",
                "teacher_id": str(subject),
            },
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(send, range(5)))
    assert all(r.status_code == 201 for r in results)
    assert len({r.json()["id"] for r in results}) == 1
    with closing(sqlite3.connect(file)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1


@pytest.mark.integration
def test_course_lengths(live):
    c, file = live
    url = "/api/v1/courses"
    subject = uuid4()
    auth = {
        "Authorization": "Bearer "
        + token("test-token", subject, "admin", int(time.time()) + 600)
    }

    def create(title, description):
        return c.post(
            url,
            headers={**auth, "Idempotency-Key": str(uuid4())},
            json={
                "teacher_id": str(subject),
                "title": title,
                "description": description,
            },
        )

    assert create("a" * 16, "d" * 32).status_code == 422
    assert create("Test", "d" * 31).status_code == 422
    created = create("a" * 15, "d" * 32)
    assert created.status_code == 201
    path = url + "/" + created.json()["id"]
    for change in ({"title": ""}, {"title": "a" * 16}, {"description": "d" * 31}):
        assert c.patch(path, headers=auth, json=change).status_code == 422
    assert c.patch(path, headers=auth, json={"title": "Test"}).status_code == 200
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("UPDATE courses SET title = ?", ("PythonPythonPython",))
    assert c.get(path).json()["title"] == "PythonPythonPython"
    assert c.get(url).status_code == 200


@pytest.mark.integration
def test_course_and_submission_permissions(live):
    c, _ = live
    teacher_id = uuid4()

    def auth(role, subject=None):
        jwt = token("test-token", subject or uuid4(), role, int(time.time()) + 600)
        return {"Authorization": "Bearer " + jwt, "Idempotency-Key": str(uuid4())}

    admin = auth("admin")
    teacher = auth("professor", teacher_id)
    other = auth("professor")
    student = auth("student")
    courses = "/api/v1/courses"
    assignments = "/api/v1/assignments"
    submissions = "/api/v1/submissions"
    data = {"title": "Python", "teacher_id": str(teacher_id)}
    assert c.post(courses, headers=admin, json=data).status_code == 422
    data["description"] = "D" * 32
    cid = c.post(courses, headers=admin, json=data).json()["id"]
    course = courses + "/" + cid
    assert c.patch(course, headers=admin, json={"description": None}).status_code == 422
    assert c.patch(course, headers=other, json={"title": "Other"}).status_code == 403
    assert c.delete(course, headers=teacher).status_code == 403

    today = datetime.now(UTC).date()
    task = dict(
        title="Lab",
        course_id=cid,
        attempts_limit=3,
        date_start=str(today),
        date_end=str(today),
    )
    assert c.post(assignments, headers=other, json=task).status_code == 403
    aid = c.post(assignments, headers=teacher, json=task).json()["id"]
    assignment = assignments + "/" + aid
    assert (
        c.patch(assignment, headers=other, json={"title": "Other"}).status_code == 403
    )
    assert c.delete(assignment, headers=other).status_code == 403
    body = dict(assignment_id=aid, repository_url="https://example.org/repo")
    assert c.post(submissions, headers=student, json=body).status_code == 409
    assert (
        c.patch(course, headers=teacher, json={"status": "ACTIVE"}).status_code == 200
    )
    sid = c.post(submissions, headers=student, json=body).json()["id"]
    path = submissions + "/" + sid
    review = path + "/review"
    mark = dict(type="MANUAL", status="PASSED", mark=8)
    assert c.get(path).status_code == 401
    assert c.get(path, headers=student).status_code == 200
    assert c.get(path, headers=teacher).status_code == 200
    assert c.get(path + "/artifacts", headers=other).status_code == 403
    assert c.post(review, headers=other, json=mark).status_code == 403
    no_key = {"Authorization": teacher["Authorization"]}
    assert c.post(review, headers=no_key, json=mark).status_code == 422
    original = c.post(review, headers=teacher, json=mark)
    assert original.status_code == 201
    assert c.post(review, headers=teacher, json=mark).json() == original.json()
    assert c.post(review, headers=teacher, json=dict(mark, mark=9)).status_code == 409
    assert c.patch(review, headers=other, json={"mark": 9}).status_code == 403
    for stranger in (other, auth("student")):
        assert c.get(path, headers=stranger).status_code == 403
        assert c.get(review, headers=stranger).status_code == 403
    assert c.get(review, headers=student).json()["mark"] == 8
    assert c.delete(course, headers=admin).status_code == 204


@pytest.mark.integration
def test_outbox_failure_returns_500_and_rolls_back(live, monkeypatch):
    from unittest.mock import AsyncMock

    from src.core.usecases import Courses

    client, file = live
    rid = str(uuid4())
    path = "/api/v1/courses"
    jwt = token("test-token", uuid4(), "admin", int(time.time()) + 600)
    headers = {
        "Authorization": "Bearer " + jwt,
        "Idempotency-Key": str(uuid4()),
        "X-Request-ID": rid,
    }
    body = {"title": "Python", "description": "D" * 32, "teacher_id": str(uuid4())}
    failure = AsyncMock(side_effect=RuntimeError("private diagnostic detail"))
    with monkeypatch.context() as patch:
        patch.setattr(Courses, "event", failure)
        response = client.post(path, headers=headers, json=body)
    failure.assert_awaited_once()
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == rid
    assert response.json() == {
        "code": "HTTP_500",
        "message": "Internal server error",
        "status": 500,
        "path": path,
        "request_id": rid,
    }
    with closing(sqlite3.connect(file)) as db:
        assert db.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] == 0
    assert client.post(path, headers=headers, json=body).status_code == 201
    spec = client.get("/openapi.json").json()
    assert "500" in spec["paths"][path]["post"]["responses"]
