from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from services.progress.config import get_settings
from shared.api_docs import HealthResponse, ReadyResponse, errors
from shared.database import connect, initialize
from shared.error_handling import install_error_handlers, upstream_unavailable
from shared.observability import configure_logging, current_request_id, install_request_logging
from shared.security import create_token, current_user
from shared.validation import BodyId, PathId

SCHEMA = """
CREATE TABLE IF NOT EXISTS progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    course_id INTEGER NOT NULL,
    lesson_id TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, course_id, lesson_id)
);
"""


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_settings()  # fail fast on invalid configuration
    initialize(SCHEMA)
    yield


logger = configure_logging("progress-service")

app = FastAPI(title="Progress Service", version="1.0.0", description="Track course lesson completion.")
app.router.lifespan_context = lifespan
install_request_logging(app, "progress-service")
install_error_handlers(app, "progress-service")


class ProgressUpdate(BaseModel):
    course_id: BodyId
    lesson_id: str = Field(min_length=1, max_length=100)
    completed: bool


class ProgressResponse(BaseModel):
    id: int
    user_id: str
    course_id: int
    lesson_id: str
    completed: bool
    updated_at: str


@app.get("/health", response_model=HealthResponse, tags=["Operations"], summary="Liveness")
def health():
    return {"status": "ok", "service": "progress-service"}


@app.get("/ready", response_model=ReadyResponse, tags=["Operations"], summary="Readiness", responses=errors(503))
def ready():
    with connect() as connection:
        # Reads the file, unlike a bare SELECT 1.
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    return {"status": "ready"}


@app.put(
    "/progress",
    response_model=ProgressResponse,
    tags=["Progress"],
    summary="Create or update lesson progress",
    responses=errors(401, 403, 404, 422, 502, 503, 504),
)
async def update_progress(payload: ProgressUpdate, user: Annotated[dict, Depends(current_user)]):
    settings = get_settings()
    headers = {
        "Authorization": f"Bearer {forward_token(user)}",
        "X-Request-ID": current_request_id(),
    }
    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        try:
            response = await client.get(
                f"{settings.enrollment_service_url}/enrollments/courses/{payload.course_id}/mine", headers=headers
            )
        except httpx.HTTPError as error:
            logger.error("Enrollment service call failed", extra={"fields": {"error_type": type(error).__name__}})
            raise upstream_unavailable("Enrollment service", error) from error
        if response.status_code != 200:
            raise unexpected_response("Enrollment service", response)
        try:
            enrolled = response.json()["enrolled"]
        except (ValueError, KeyError, TypeError) as error:
            raise unexpected_response("Enrollment service", response) from error
        if not enrolled:
            logger.warning("Progress rejected: not enrolled", extra={"fields": {"course_id": payload.course_id}})
            raise HTTPException(status_code=403, detail="Enroll in the course before tracking progress")

        try:
            lessons = await client.get(f"{settings.course_service_url}/courses/{payload.course_id}/lessons", headers=headers)
        except httpx.HTTPError as error:
            logger.error("Course service call failed", extra={"fields": {"error_type": type(error).__name__}})
            raise upstream_unavailable("Course service", error) from error
    if lessons.status_code == 404:
        raise HTTPException(status_code=404, detail="Course not found")
    if lessons.status_code != 200:
        raise unexpected_response("Course service", lessons)
    try:
        lesson_ids = {str(lesson["id"]) for lesson in lessons.json()}
    except (ValueError, KeyError, TypeError) as error:
        raise unexpected_response("Course service", lessons) from error
    if payload.lesson_id not in lesson_ids:
        raise HTTPException(status_code=404, detail="Lesson not found in this course")

    # Waiting for the database must not block the event loop (and /health with it).
    result = await run_in_threadpool(_store_progress, user["sub"], payload)
    logger.info(
        "Lesson progress updated",
        extra={"fields": {"course_id": payload.course_id, "lesson_id": payload.lesson_id, "completed": payload.completed}},
    )
    return result


@app.get(
    "/progress/{course_id}",
    response_model=list[ProgressResponse],
    tags=["Progress"],
    summary="List lesson progress for a course",
    responses=errors(401, 422, 503),
)
def course_progress(course_id: PathId, user: Annotated[dict, Depends(current_user)]):
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM progress WHERE user_id = ? AND course_id = ? ORDER BY lesson_id",
            (user["sub"], course_id),
        ).fetchall()
    result = [dict(row) for row in rows]
    for item in result:
        item["completed"] = bool(item["completed"])
    return result


def _store_progress(user_id: str, payload: ProgressUpdate) -> dict:
    with connect() as connection:
        connection.execute(
            """INSERT INTO progress (user_id, course_id, lesson_id, completed, updated_at)
               VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(user_id, course_id, lesson_id) DO UPDATE SET
               completed = excluded.completed, updated_at = CURRENT_TIMESTAMP""",
            (user_id, payload.course_id, payload.lesson_id, int(payload.completed)),
        )
        row = connection.execute(
            "SELECT * FROM progress WHERE user_id = ? AND course_id = ? AND lesson_id = ?",
            (user_id, payload.course_id, payload.lesson_id),
        ).fetchone()
    return {**dict(row), "completed": bool(row["completed"])}


def unexpected_response(service_name: str, response: httpx.Response) -> HTTPException:
    logger.error(
        "%s returned an unexpected response", service_name, extra={"fields": {"status": response.status_code}}
    )
    return HTTPException(status_code=502, detail=f"{service_name} returned an unexpected response")


def forward_token(user: dict) -> str:
    return create_token(user["sub"], user["role"], expires_in=60)
