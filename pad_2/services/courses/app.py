from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints, field_validator

from services.courses.config import get_settings
from shared.api_docs import HealthResponse, ReadyResponse, errors
from shared.database import connect, initialize
from shared.error_handling import install_error_handlers
from shared.observability import configure_logging, install_request_logging
from shared.security import current_user, require_admin
from shared.validation import SQLITE_MAX_INT, PathId

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    instructor_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(course_id, position)
);
"""

logger = configure_logging("course-service")

COURSE_QUERY = (
    "SELECT c.*, (SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id) AS lesson_count "
    "FROM courses c"
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_settings()  # fail fast on invalid configuration
    initialize(SCHEMA)
    yield


app = FastAPI(title="Course Service", version="1.0.0", description="Course catalog and administration.")
app.router.lifespan_context = lifespan
install_request_logging(app, "course-service")
install_error_handlers(app, "course-service")


CourseTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)]
CourseDescription = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
LessonTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class CourseCreate(BaseModel):
    title: CourseTitle
    description: CourseDescription


class CourseUpdate(BaseModel):
    title: CourseTitle | None = None
    description: CourseDescription | None = None

    @field_validator("title", "description")
    @classmethod
    def reject_null(cls, value: str | None) -> str:
        # Fields may be omitted, but an explicit null would violate NOT NULL.
        if value is None:
            raise ValueError("must not be null")
        return value


class LessonCreate(BaseModel):
    title: LessonTitle
    content: str = Field(default="", max_length=20000)


class CourseResponse(BaseModel):
    id: int
    title: str
    description: str
    instructor_id: str
    created_at: str
    lesson_count: int


class LessonResponse(BaseModel):
    id: int
    course_id: int
    title: str
    content: str
    position: int
    created_at: str


@app.get("/health", response_model=HealthResponse, tags=["Operations"], summary="Liveness")
def health():
    return {"status": "ok", "service": "course-service"}


@app.get("/ready", response_model=ReadyResponse, tags=["Operations"], summary="Readiness", responses=errors(503))
def ready():
    with connect() as connection:
        # Reads the file, unlike a bare SELECT 1.
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    return {"status": "ready"}


@app.get(
    "/courses",
    response_model=list[CourseResponse],
    tags=["Courses"],
    summary="List courses",
    responses=errors(401, 422, 503),
)
def list_courses(
    _: Annotated[dict, Depends(current_user)],
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=SQLITE_MAX_INT),
):
    with connect() as connection:
        rows = connection.execute(
            f"{COURSE_QUERY} ORDER BY c.id LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
    return [dict(row) for row in rows]


@app.get(
    "/courses/{course_id}",
    response_model=CourseResponse,
    tags=["Courses"],
    summary="Get a course",
    responses=errors(401, 404, 422, 503),
)
def get_course(course_id: PathId, _: Annotated[dict, Depends(current_user)]):
    with connect() as connection:
        row = connection.execute(f"{COURSE_QUERY} WHERE c.id = ?", (course_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return dict(row)


@app.post(
    "/courses",
    status_code=201,
    response_model=CourseResponse,
    tags=["Courses"],
    summary="Create a course (administrator)",
    responses=errors(401, 403, 422, 503),
)
def create_course(payload: CourseCreate, admin: Annotated[dict, Depends(require_admin)]):
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO courses (title, description, instructor_id) VALUES (?, ?, ?)",
            (payload.title, payload.description, admin["sub"]),
        )
        row = connection.execute(f"{COURSE_QUERY} WHERE c.id = ?", (cursor.lastrowid,)).fetchone()
    logger.info("Course created", extra={"fields": {"course_id": row["id"], "admin_id": admin["sub"]}})
    return dict(row)


@app.patch(
    "/courses/{course_id}",
    response_model=CourseResponse,
    tags=["Courses"],
    summary="Update a course (administrator)",
    responses=errors(400, 401, 403, 404, 422, 503),
)
def update_course(course_id: PathId, payload: CourseUpdate, _: Annotated[dict, Depends(require_admin)]):
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="At least one field must be provided")
    with connect() as connection:
        row = connection.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Course not found")
        values = {**dict(row), **changes}
        connection.execute(
            "UPDATE courses SET title = ?, description = ? WHERE id = ?",
            (values["title"], values["description"], course_id),
        )
        updated = connection.execute(f"{COURSE_QUERY} WHERE c.id = ?", (course_id,)).fetchone()
    logger.info("Course updated", extra={"fields": {"course_id": course_id, "changed": sorted(changes)}})
    return dict(updated)


def _require_course(connection, course_id: int) -> None:
    if connection.execute("SELECT 1 FROM courses WHERE id = ?", (course_id,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Course not found")


@app.get(
    "/courses/{course_id}/lessons",
    response_model=list[LessonResponse],
    tags=["Courses"],
    summary="List lessons of a course",
    responses=errors(401, 404, 422, 503),
)
def list_lessons(course_id: PathId, _: Annotated[dict, Depends(current_user)]):
    with connect() as connection:
        _require_course(connection, course_id)
        rows = connection.execute(
            "SELECT * FROM lessons WHERE course_id = ? ORDER BY position", (course_id,)
        ).fetchall()
    return [dict(row) for row in rows]


@app.post(
    "/courses/{course_id}/lessons",
    status_code=201,
    response_model=LessonResponse,
    tags=["Courses"],
    summary="Add a lesson (administrator)",
    responses=errors(401, 403, 404, 422, 503),
)
def create_lesson(course_id: PathId, payload: LessonCreate, _: Annotated[dict, Depends(require_admin)]):
    with connect() as connection:
        _require_course(connection, course_id)
        # One statement, so concurrent requests cannot compute the same position.
        cursor = connection.execute(
            """INSERT INTO lessons (course_id, title, content, position)
               SELECT ?, ?, ?, COALESCE(MAX(position), 0) + 1 FROM lessons WHERE course_id = ?""",
            (course_id, payload.title, payload.content, course_id),
        )
        row = connection.execute("SELECT * FROM lessons WHERE id = ?", (cursor.lastrowid,)).fetchone()
    logger.info("Lesson created", extra={"fields": {"course_id": course_id, "lesson_id": row["id"]}})
    return dict(row)
