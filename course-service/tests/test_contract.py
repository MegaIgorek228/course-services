import time
from uuid import uuid4

import yaml
from fastapi.testclient import TestClient
from src.core.config import Settings
from src.web.app import create_app
from src.web.routers import service_router
from src.web.security import token

SECRET = "local-test-signing-secret-not-a-deployment-key"


def headers(role, key=None, expires=None):
    value = token(SECRET, uuid4(), role, expires or int(time.time()) + 600)
    return {"Authorization": f"Bearer {value}", "Idempotency-Key": str(key or uuid4())}


def client():
    return TestClient(create_app(Settings(jwt_secret=SECRET), (service_router,)))


def test_openapi_contract_routes_and_success_codes():
    c = client()
    admin, teacher, student = (
        headers(role) for role in ("admin", "professor", "student")
    )
    covered = set()

    def call(method, route, code, id=None, **kw):
        path = route if id is None else route.replace("{id}", id)
        result = c.request(method, f"/api/v1{path}", **kw)
        assert result.status_code == code, result.text
        assert result.headers["X-Request-ID"]
        covered.add((method.lower(), f"/api/v1{route}"))
        return result.json() if result.content else None

    course = call(
        "POST",
        "/courses",
        201,
        headers=admin,
        json={"title": "Introduction to Python", "teacher_id": str(uuid4())},
    )["id"]
    assert call("GET", "/courses", 200)["pagination"]["total"] == 1
    assert call("GET", "/courses/{id}", 200, id=course)["id"] == course
    call(
        "PATCH",
        "/courses/{id}",
        200,
        id=course,
        headers=teacher,
        json={"status": "ACTIVE"},
    )
    assignment = call(
        "POST",
        "/assignments",
        201,
        headers=teacher,
        json={
            "title": "Assignment one",
            "course_id": course,
            "attempts_limit": 3,
            "date_start": "2026-01-01",
            "date_end": "2026-02-01",
        },
    )["id"]
    call("GET", "/assignments", 200)
    call("GET", "/assignments/{id}", 200, id=assignment)
    call(
        "PATCH",
        "/assignments/{id}",
        200,
        id=assignment,
        headers=teacher,
        json={"attempts_limit": 4},
    )
    submission = call(
        "POST",
        "/submissions",
        201,
        headers=student,
        json={
            "assignment_id": assignment,
            "repository_url": "https://example.com/repo",
        },
    )["id"]
    call("GET", "/submissions/{id}", 200, id=submission)
    assert (
        call("GET", "/submissions/{id}/artifacts", 200, id=submission, headers=teacher)
        == []
    )
    call(
        "POST",
        "/submissions/{id}/review",
        201,
        id=submission,
        headers=teacher,
        json={
            "type": "MANUAL",
            "mark": 8,
            "status": "PASSED",
        },
    )
    call("GET", "/submissions/{id}/review", 200, id=submission, headers=student)
    call(
        "PATCH",
        "/submissions/{id}/review",
        200,
        id=submission,
        headers=teacher,
        json={"mark": 9},
    )
    call("DELETE", "/assignments/{id}", 204, id=assignment, headers=teacher)
    call("DELETE", "/courses/{id}", 204, id=course, headers=admin)
    with open("openapi.yaml", encoding="utf-8") as fh:
        contract = yaml.safe_load(fh)
    assert covered == {
        (m, path)
        for path, methods in contract["paths"].items()
        for m in methods
        if m in {"get", "post", "patch", "delete"}
    }


def test_validation_and_correlation():
    c = client()
    rid = str(uuid4())
    result = c.get("/api/v1/assignments?offset=-1", headers={"X-Request-ID": rid})
    assert result.status_code == 422
    assert result.json()["request_id"] == result.headers["X-Request-ID"] == rid
    bad_id = c.get("/api/v1/courses/not-a-uuid")
    assert bad_id.status_code == 422
    assert c.get(f"/api/v1/courses/{uuid4()}").status_code == 404


def test_roles_expiration_and_idempotency():
    c = client()
    path = "/api/v1/courses"
    body = {"title": "Introduction to Python", "teacher_id": str(uuid4())}
    assert c.post(path, json=body).status_code == 401
    assert c.post(path, json=body, headers=headers("student")).status_code == 403
    assert (
        c.post(path, json=body, headers=headers("admin", expires=1)).status_code == 401
    )
    auth = headers("admin")
    assert (
        c.post(
            path,
            json=body,
            headers={k: v for k, v in auth.items() if k != "Idempotency-Key"},
        ).status_code
        == 422
    )
    assert c.post(path, json=body, headers=auth).status_code == 201
    assert c.post(path, json=body, headers=auth).status_code == 201
    assert (
        c.post(
            path, json={**body, "title": "A different course title"}, headers=auth
        ).status_code
        == 409
    )
    assert c.get(path).json()["pagination"]["total"] == 1
