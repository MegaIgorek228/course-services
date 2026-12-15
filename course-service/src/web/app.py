import logging
from contextvars import ContextVar
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from src.core.artifact_probe import ArtifactProbe
from src.web.api import api
from src.web.lifespans import lifespan_app
from src.web.mock_data import MockCourses, Problem

request_id = ContextVar("request_id", default=None)


def error(request, status, message):
    return JSONResponse(
        {
            "code": f"HTTP_{status}",
            "message": str(message),
            "status": status,
            "path": request.url.path,
            "request_id": request_id.get(),
        },
        status_code=status,
        headers={"WWW-Authenticate": "Bearer"} if status == 401 else {},
    )


def create_app(settings, routers: tuple, **kwargs):
    kwargs.setdefault("lifespan", lifespan_app)
    app = FastAPI(**settings.app.model_dump(), **kwargs)
    app.state.settings = settings
    app.state.artifact_probe = ArtifactProbe(settings)
    app.state.mock_courses = MockCourses()
    for router in (*routers, api):
        app.include_router(router)

    @app.middleware("http")
    async def correlation(request, call_next):
        try:
            rid = str(UUID(request.headers.get("X-Request-ID", "")))
        except ValueError:
            rid = str(uuid4())
        token = request_id.set(rid)
        try:
            try:
                response = await call_next(request)
            except Exception:
                logging.getLogger(__name__).exception("Unhandled request %s", rid)
                response = error(request, 500, "Internal server error")
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            request_id.reset(token)

    @app.exception_handler(Problem)
    async def problem(request: Request, exc: Problem):
        return error(request, exc.status, exc)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return error(
            request, 422, "; ".join(f"{e['loc']}: {e['msg']}" for e in exc.errors())
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if request.url.path.startswith("/api/v1/"):
            return error(request, exc.status_code, exc.detail)
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    return app
