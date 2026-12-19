"""Application rules; repository and transaction implementation are injected."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel

from src.core import contracts as dto
from src.core.ports import Problem, UnitOfWork

SCHEMAS: dict[str, type[BaseModel]] = {
    "course": dto.Course,
    "assignment": dto.Assignment,
    "submission": dto.Submission,
    "review": dto.Review,
}


def now():
    return datetime.now(UTC).isoformat()


def view(kind, obj):
    return (
        SCHEMAS[kind].model_validate(obj, from_attributes=True).model_dump(mode="json")
    )


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


class Courses:
    def __init__(self, uow: UnitOfWork):
        self.repo = uow.repo

    async def require(self, kind, id):
        obj = await self.repo.get(kind, id)
        if obj is None:
            raise Problem(404, f"{kind} not found")
        return obj

    async def check_course(self, course_id, actor):
        if actor.role == "admin":
            return
        course = await self.require("course", course_id)
        if actor.role != "professor" or course.teacher_id != actor.id:
            raise Problem(403, "Not assigned to this course")

    async def check_assignment(self, assignment_id, actor):
        assignment = await self.require("assignment", assignment_id)
        await self.check_course(assignment.course_id, actor)

    async def access_submission(self, submission_id, actor):
        submission = await self.require("submission", submission_id)
        if actor.role == "student":
            if submission.student_id != actor.id:
                raise Problem(403, "Not your submission")
        else:
            await self.check_assignment(submission.assignment_id, actor)
        return submission

    async def page(self, kind, offset, limit):
        rows, total = await self.repo.page(kind, offset, limit)
        return {
            "data": [view(kind, obj) for obj in rows],
            "pagination": {"offset": offset, "limit": limit, "total": total},
        }

    async def event(self, kind, id, data):
        await self.repo.save(
            "outbox",
            id=str(uuid4()),
            event=kind,
            aggregate_id=str(id),
            payload=data,
            created_at=now(),
        )

    async def replay(self, scope, key, data):
        row = await self.repo.receipt(scope, str(key))
        if row and row.fingerprint != fingerprint(data):
            raise Problem(409, "Key already used for a different request")
        return row.response if row else None

    async def remember(self, scope, key, data, result):
        await self.repo.save(
            "receipt",
            id=str(uuid4()),
            scope=scope,
            key=str(key),
            fingerprint=fingerprint(data),
            response=result,
        )

    async def create(self, kind, body, actor, key=None, parent=None):
        data = body.model_dump(mode="json")
        scope = f"{actor}:{kind}"
        if kind == "review":
            scope = f"{actor}:review:{parent}"
        if key and (previous := await self.replay(scope, key, data)):
            return previous
        stamp = now()
        values = dict(data, id=str(uuid4()))
        if kind == "course":
            values.update(status="DRAFT", created_at=stamp, updated_at=stamp)
        elif kind == "assignment":
            await self.require("course", data["course_id"])
            self.dates(data["date_start"], data["date_end"])
            values.update(created_at=stamp, updated_at=stamp)
        elif kind == "submission":
            assignment = await self.require("assignment", data["assignment_id"])
            course = await self.require("course", assignment.course_id)
            if course.status != "ACTIVE":
                raise Problem(409, "Course is not active")
            today = stamp[:10]  # UTC date in ISO format
            if not assignment.date_start <= today <= assignment.date_end:
                raise Problem(409, "Outside submission period")
            if (
                await self.repo.count_attempts(assignment.id, actor)
                >= assignment.attempts_limit
            ):
                raise Problem(409, "Attempts limit reached")
            values.update(
                student_id=actor, submitted_at=stamp, status="SUBMITTED", review=None
            )
        else:
            await self.require("submission", parent)
            if await self.repo.get("review", parent):
                raise Problem(409, "Review already exists")
            values.update(submission_id=str(parent), created_at=stamp)
        obj = await self.repo.save(kind, **values)
        result = view(kind, obj)
        await self.event(f"{kind}.created", obj.id, result)
        if key:
            await self.remember(scope, key, data, result)
        return result

    @staticmethod
    def dates(start, end):
        if start > end:
            raise Problem(422, "date_start must not follow date_end")

    async def update(self, kind, id, body):
        obj = await self.require(kind, id)
        data = body.model_dump(mode="json", exclude_unset=True)
        if kind == "course" and data.get("description", "") is None:
            raise Problem(422, "Course description cannot be null")
        for key, value in data.items():
            if value is None and key not in {
                "description",
                "feedback",
                "materials_url",
            }:
                raise Problem(422, f"{key} cannot be null")
        if kind == "assignment":
            self.dates(
                data.get("date_start", obj.date_start),
                data.get("date_end", obj.date_end),
            )
        for key, value in data.items():
            setattr(obj, key, value)
        if kind != "review":
            obj.updated_at = now()
        result = view(kind, obj)
        await self.event(f"{kind}.updated", obj.id, result)
        return result

    async def delete(self, kind, id):
        obj = await self.require(kind, id)
        await self.repo.delete(obj)
        await self.event(f"{kind}.deleted", id, {"id": str(id)})

    async def artifact_ready(self, key, data):
        scope = "artifact-webhook"
        if previous := await self.replay(scope, key, data):
            return previous
        sub = await self.require("submission", data["submission_id"])
        sub.artifacts_url = data["artifacts_url"]
        result = {"accepted": True}
        await self.event("artifacts.ready", sub.id, data)
        await self.remember(scope, key, data, result)
        return result
