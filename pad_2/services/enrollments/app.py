import sqlite3
import json
import threading
import uuid
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from services.enrollments.config import get_settings
from shared.api_docs import HealthResponse, ReadyResponse, errors
from shared.database import connect, initialize
from shared.error_handling import install_error_handlers, upstream_unavailable
from shared.events import publish_event
from shared.observability import configure_logging, current_request_id, install_request_logging
from shared.security import create_token, current_user
from shared.validation import BodyId, PathId

SCHEMA = """
CREATE TABLE IF NOT EXISTS enrollments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    course_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, course_id)
);
CREATE TABLE IF NOT EXISTS outbox (
    event_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

logger = configure_logging("enrollment-service")
stop_worker = threading.Event()


def publish_pending_events():
    with connect() as connection:
        pending = connection.execute(
            "SELECT event_id, payload FROM outbox ORDER BY created_at LIMIT ?",
            (get_settings().outbox_batch_size,),
        ).fetchall()
    for row in pending:
        event = json.loads(row["payload"])
        publish_event(event)
        with connect() as connection:
            connection.execute("DELETE FROM outbox WHERE event_id = ?", (row["event_id"],))
        logger.info(
            "Event published",
            extra={
                "request_id": event.get("request_id", ""),
                "fields": {"event_id": event["event_id"], "event_type": event.get("event_type")},
            },
        )


def _publish_outbox():
    while not stop_worker.is_set():
        try:
            publish_pending_events()
        except Exception:
            logger.exception("Enrollment event delivery failed; pending events will be retried")
        stop_worker.wait(get_settings().outbox_poll_seconds)


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_settings()  # fail fast on invalid configuration
    initialize(SCHEMA)
    stop_worker.clear()
    worker = threading.Thread(target=_publish_outbox, name="enrollment-outbox", daemon=True)
    worker.start()
    yield
    stop_worker.set()


app = FastAPI(title="Enrollment Service", version="1.0.0", description="Course enrollment and durable event outbox.")
app.router.lifespan_context = lifespan
install_request_logging(app, "enrollment-service")
install_error_handlers(app, "enrollment-service")


class EnrollmentCreate(BaseModel):
    course_id: BodyId


class EnrollmentResponse(BaseModel):
    id: int
    user_id: str
    course_id: int
    created_at: str


class EnrollmentStatusResponse(BaseModel):
    enrolled: bool


@app.get("/health", response_model=HealthResponse, tags=["Operations"], summary="Liveness")
def health():
    return {"status": "ok", "service": "enrollment-service"}


@app.get("/ready", response_model=ReadyResponse, tags=["Operations"], summary="Readiness", responses=errors(503))
def ready():
    with connect() as connection:
        # Reads the file, unlike a bare SELECT 1.
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    return {"status": "ready"}


@app.post(
    "/enrollments",
    status_code=201,
    response_model=EnrollmentResponse,
    tags=["Enrollments"],
    summary="Enroll in a course",
    responses=errors(401, 404, 409, 422, 502, 503, 504),
)
async def enroll(payload: EnrollmentCreate, user: Annotated[dict, Depends(current_user)]):
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
            response = await client.get(
                f"{settings.course_service_url}/courses/{payload.course_id}",
                headers={
                    "Authorization": f"Bearer {user_token(user)}",
                    "X-Request-ID": current_request_id(),
                },
            )
    except httpx.HTTPError as error:
        logger.error("Course service call failed", extra={"fields": {"error_type": type(error).__name__}})
        raise upstream_unavailable("Course service", error) from error
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Course not found")
    if response.status_code != 200:
        logger.error("Course service returned an unexpected status", extra={"fields": {"status": response.status_code}})
        raise HTTPException(status_code=502, detail="Course service returned an unexpected response")
    try:
        course_title = response.json()["title"]
    except (ValueError, KeyError, TypeError) as error:
        logger.error("Course service returned an invalid body")
        raise HTTPException(status_code=502, detail="Course service returned an unexpected response") from error

    event_id = str(uuid.uuid4())
    event = {
        "event_id": event_id,
        "event_type": "enrollment.created",
        "user_id": user["sub"],
        "course_id": payload.course_id,
        "course_title": course_title,
        "request_id": current_request_id(),
    }
    try:
        # Waiting for the database must not block the event loop (and /health with it).
        enrollment = await run_in_threadpool(_store_enrollment, event)
    except sqlite3.IntegrityError as error:
        logger.warning("Enrollment rejected: already enrolled", extra={"fields": {"course_id": payload.course_id}})
        raise HTTPException(status_code=409, detail="Already enrolled in this course") from error
    logger.info(
        "Enrollment created",
        extra={"fields": {"enrollment_id": enrollment["id"], "course_id": payload.course_id, "event_id": event_id}},
    )
    return enrollment


def _store_enrollment(event: dict) -> dict:
    """Save the enrollment and its event in one transaction."""
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO enrollments (user_id, course_id) VALUES (?, ?)",
            (event["user_id"], event["course_id"]),
        )
        connection.execute(
            "INSERT INTO outbox (event_id, payload) VALUES (?, ?)",
            (event["event_id"], json.dumps(event)),
        )
        row = connection.execute("SELECT * FROM enrollments WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


def user_token(user: dict) -> str:
    return create_token(user["sub"], user["role"], expires_in=60)


@app.get(
    "/enrollments",
    response_model=list[EnrollmentResponse],
    tags=["Enrollments"],
    summary="List the current user's enrollments",
    responses=errors(401, 503),
)
def my_enrollments(user: Annotated[dict, Depends(current_user)]):
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM enrollments WHERE user_id = ? ORDER BY created_at DESC", (user["sub"],)
        ).fetchall()
    return [dict(row) for row in rows]


@app.get(
    "/enrollments/courses/{course_id}/mine",
    response_model=EnrollmentStatusResponse,
    tags=["Enrollments"],
    summary="Check enrollment (used by Progress Service)",
    responses=errors(401, 422, 503),
)
def check_enrollment(course_id: PathId, user: Annotated[dict, Depends(current_user)]):
    with connect() as connection:
        row = connection.execute(
            "SELECT id FROM enrollments WHERE user_id = ? AND course_id = ?",
            (user["sub"], course_id),
        ).fetchone()
    return {"enrolled": row is not None}
