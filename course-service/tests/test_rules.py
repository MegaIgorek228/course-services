"""Business rules with a fake repository, independent of Docker and SQLite."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import AnyUrl
from src.core.contracts import ReviewCreate, Status3, SubmissionCreate, Type
from src.core.ports import Problem, Repository
from src.core.usecases import Courses, fingerprint


@pytest.fixture
def service():
    return Courses(SimpleNamespace(repo=AsyncMock(spec=Repository)))


@pytest.mark.unit
def test_reversed_assignment_dates():
    with pytest.raises(Problem) as error:
        Courses.dates("2026-09-02", "2026-09-01")
    assert error.value.status == 422


@pytest.mark.unit
def test_same_day_assignment_is_valid():
    Courses.dates("2026-09-01", "2026-09-01")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_attempt_limit_blocks_submission_before_write(service):
    course_task = uuid4()
    student = str(uuid4())
    service.repo.get.side_effect = [
        SimpleNamespace(
            id=str(course_task),
            course_id="c",
            attempts_limit=3,
            date_start="2000-01-01",
            date_end="2099-12-31",
        ),
        SimpleNamespace(status="ACTIVE"),
    ]
    service.repo.count_attempts.return_value = 3
    body = SubmissionCreate(
        assignment_id=course_task, repository_url=AnyUrl("https://example.org/lab")
    )
    with pytest.raises(Problem) as error:
        await service.create("submission", body, student)
    assert error.value.status == 409
    service.repo.count_attempts.assert_awaited_once_with(str(course_task), student)
    service.repo.save.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_duplicate_review_is_rejected(service):
    service.repo.get.side_effect = [object(), object()]
    body = ReviewCreate(type=Type.MANUAL, mark=8, status=Status3.PASSED)
    with pytest.raises(Problem) as error:
        await service.create("review", body, "teacher", parent=uuid4())
    assert error.value.status == 409
    service.repo.save.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_request_replay_ignores_json_key_order(service):
    service.repo.receipt.return_value = SimpleNamespace(
        fingerprint=fingerprint({"a": 1, "b": 2}), response={"id": "original"}
    )
    assert await service.replay("course", "key", {"b": 2, "a": 1}) == {"id": "original"}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_same_key_for_changed_data_is_conflict(service):
    service.repo.receipt.return_value = SimpleNamespace(
        fingerprint=fingerprint({"mark": 8})
    )
    with pytest.raises(Problem) as error:
        await service.replay("scope", "key", {"mark": 9})
    assert error.value.status == 409


@pytest.mark.unit
@pytest.mark.asyncio
async def test_duplicate_webhook_does_not_emit_event(service):
    data = {
        "submission_id": str(uuid4()),
        "artifacts_url": "https://example.org/lab.zip",
    }
    service.repo.receipt.return_value = SimpleNamespace(
        fingerprint=fingerprint(data), response={"accepted": True}
    )
    assert await service.artifact_ready(uuid4(), data) == {"accepted": True}
    service.repo.get.assert_not_awaited()
    service.repo.save.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_missing_submission_does_not_create_artifact(service):
    service.repo.receipt.return_value = None
    service.repo.get.return_value = None
    with pytest.raises(Problem) as error:
        await service.artifact_ready(uuid4(), {"submission_id": str(uuid4())})
    assert error.value.status == 404
    service.repo.save.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_deletion_records_aggregate_id(service):
    obj = object()
    service.repo.get.return_value = obj
    cid = uuid4()
    await service.delete("course", cid)
    service.repo.delete.assert_awaited_once_with(obj)
    saved = service.repo.save.await_args
    assert saved.args == ("outbox",)
    assert saved.kwargs["event"] == "course.deleted"
    assert saved.kwargs["aggregate_id"] == str(cid)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,day",
    [
        ("ACTIVE", "2026-09-01"),
        ("ACTIVE", "2026-09-03"),
        ("DRAFT", "2026-09-02"),
        ("CLOSED", "2026-09-02"),
    ],
)
async def test_submission_window(service, monkeypatch, status, day):
    monkeypatch.setattr("src.core.usecases.now", lambda: "2026-09-02T12:00:00+00:00")
    service.repo.get.side_effect = [
        SimpleNamespace(course_id="c", date_start=day, date_end=day),
        SimpleNamespace(status=status),
    ]
    body = SubmissionCreate(
        assignment_id=uuid4(), repository_url=AnyUrl("https://example.org/lab")
    )
    with pytest.raises(Problem) as error:
        await service.create("submission", body, "student")
    assert error.value.status == 409
    service.repo.save.assert_not_awaited()
