import hmac
import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, HttpUrl

from src.core import contracts as dto
from src.core.cache import check_rate, invalidate, read_card
from src.core.ports import Problem
from src.core.usecases import Courses, view
from src.db.store import SqlUnitOfWork
from src.web.security import Actor, require

api = APIRouter(
    prefix="/api/v1",
    responses={500: {"model": dto.Error, "description": "Internal server error"}},
)
Key = Annotated[UUID, Header(alias="Idempotency-Key")]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]
Admin = Annotated[Actor, Depends(require("admin"))]
Teacher = Annotated[Actor, Depends(require("professor"))]
Staff = Annotated[Actor, Depends(require("admin", "professor"))]
Student = Annotated[Actor, Depends(require("student"))]
Reader = Annotated[Actor, Depends(require("student", "professor"))]


async def cases(request: Request):
    async with SqlUnitOfWork(
        request.app.state.sessions, request.method not in {"GET", "HEAD"}
    ) as uow:
        yield Courses(uow)
    # The UnitOfWork has committed before eviction.
    if request.method in {"PATCH", "DELETE"} and request.url.path.startswith(
        "/api/v1/courses/"
    ):
        await invalidate(request.app.state.redis, UUID(request.path_params["id"]))


Service = Annotated[Courses, Depends(cases, scope="function")]


@api.get("/courses", response_model=dto.CoursesList)
async def courses(s: Service, offset: Offset = 0, limit: Limit = 10):
    return await s.page("course", offset, limit)


@api.post("/courses", status_code=201, response_model=dto.Course)
async def course_create(body: dto.CourseCreate, key: Key, actor: Admin, s: Service):
    return await s.create("course", body, actor.id, key)


@api.get("/courses/{id}", response_model=dto.Course)
async def course_get(id: UUID, s: Service, request: Request, response: Response):
    state = request.app.state
    await check_rate(
        state.redis,
        request.client.host if request.client else "unknown",
        state.settings,
    )

    async def load():
        return view("course", await s.require("course", id))

    card, status = await read_card(state.redis, id, state.settings, load)
    response.headers["X-Cache"] = status
    return card


@api.patch("/courses/{id}", response_model=dto.Course)
async def course_patch(id: UUID, body: dto.CourseUpdate, actor: Staff, s: Service):
    await s.check_course(id, actor)
    return await s.update("course", id, body)


@api.delete("/courses/{id}", status_code=204)
async def course_delete(id: UUID, actor: Admin, s: Service):
    await s.delete("course", id)
    return Response(status_code=204)


@api.get("/assignments", response_model=dto.AssignmentsList)
async def assignments(s: Service, offset: Offset = 0, limit: Limit = 10):
    return await s.page("assignment", offset, limit)


@api.post("/assignments", status_code=201, response_model=dto.Assignment)
async def assignment_create(
    body: dto.AssignmentCreate, key: Key, actor: Staff, s: Service
):
    await s.check_course(body.course_id, actor)
    return await s.create("assignment", body, actor.id, key)


@api.get("/assignments/{id}", response_model=dto.Assignment)
async def assignment_get(id: UUID, s: Service):
    return view("assignment", await s.require("assignment", id))


@api.patch("/assignments/{id}", response_model=dto.Assignment)
async def assignment_patch(
    id: UUID, body: dto.AssignmentUpdate, actor: Staff, s: Service
):
    await s.check_assignment(id, actor)
    return await s.update("assignment", id, body)


@api.delete("/assignments/{id}", status_code=204)
async def assignment_delete(id: UUID, actor: Staff, s: Service):
    await s.check_assignment(id, actor)
    await s.delete("assignment", id)
    return Response(status_code=204)


@api.post("/submissions", status_code=201, response_model=dto.Submission)
async def submission_create(
    body: dto.SubmissionCreate, key: Key, actor: Student, s: Service
):
    return await s.create("submission", body, actor.id, key)


@api.get("/submissions/{id}", response_model=dto.Submission)
async def submission_get(id: UUID, actor: Reader, s: Service):
    return view("submission", await s.access_submission(id, actor))


@api.get("/submissions/{id}/artifacts", response_model=list[HttpUrl])
async def artifacts(id: UUID, request: Request, actor: Teacher, s: Service):
    row = await s.access_submission(id, actor)
    if row.artifacts_url and await request.app.state.artifacts.verify(id):
        return [row.artifacts_url]
    return []


@api.post("/submissions/{id}/review", status_code=201, response_model=dto.Review)
async def review_create(
    id: UUID, body: dto.ReviewCreate, key: Key, actor: Teacher, s: Service
):
    await s.access_submission(id, actor)
    return await s.create("review", body, actor.id, key, parent=id)


@api.get("/submissions/{id}/review", response_model=dto.Review)
async def review_get(id: UUID, actor: Reader, s: Service):
    await s.access_submission(id, actor)
    return view("review", await s.require("review", id))


@api.patch("/submissions/{id}/review", response_model=dto.Review)
async def review_patch(id: UUID, body: dto.ReviewUpdate, actor: Teacher, s: Service):
    await s.access_submission(id, actor)
    return await s.update("review", id, body)


class ArtifactReady(BaseModel):
    submission_id: UUID
    artifacts_url: HttpUrl


@api.post("/webhooks/artifacts")
async def artifact_event(
    body: ArtifactReady,
    request: Request,
    event: Annotated[UUID, Header(alias="X-Event-ID")],
    stamp: Annotated[int, Header(alias="X-Timestamp")],
    signature: Annotated[str, Header(alias="X-Signature")],
):
    cfg = request.app.state.settings
    if not cfg.webhook_secret:
        raise Problem(503, "Webhook not configured")
    signed = f"{stamp}.{event}.".encode() + await request.body()
    expected = hmac.digest(cfg.webhook_secret.encode(), signed, "sha256").hex()
    if abs(time.time() - stamp) > cfg.webhook_skew or not hmac.compare_digest(
        expected, signature
    ):
        raise Problem(401, "Invalid webhook signature or timestamp")
    async with SqlUnitOfWork(request.app.state.sessions, write=True) as uow:
        return await Courses(uow).artifact_ready(event, body.model_dump(mode="json"))
