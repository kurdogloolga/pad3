import asyncio
import json
import os
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.security import HTTPBearer
from pydantic import BaseModel, EmailStr, Field

from gateway.config import get_settings
from gateway.policy import install_gateway_policy
from shared.api_docs import ErrorResponse, HealthResponse, errors
from shared.error_handling import install_error_handlers
from shared.observability import configure_logging, install_request_logging
from shared.validation import SQLITE_MAX_INT, BodyId, PathId

SERVICES = {
    "auth": "AUTH_SERVICE_URL",
    "users": "USER_SERVICE_URL",
    "courses": "COURSE_SERVICE_URL",
    "enrollments": "ENROLLMENT_SERVICE_URL",
    "progress": "PROGRESS_SERVICE_URL",
    "notifications": "NOTIFICATION_SERVICE_URL",
}
ALLOWED_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]
HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-encoding",
    "content-length",
}

DASHBOARD_CONCURRENCY = 10

bearer_scheme = HTTPBearer(auto_error=False)
logger = configure_logging("api-gateway")


class ReadinessResponse(BaseModel):
    status: str
    services: dict[str, str]


class RegisterRequest(BaseModel):
    email: EmailStr = Field(examples=["student@example.com"])
    password: str = Field(min_length=8, max_length=128, examples=["student-password"])


class RegisterResponse(BaseModel):
    id: str
    email: EmailStr
    role: str


class LoginRequest(BaseModel):
    email: EmailStr = Field(examples=["student@example.com"])
    password: str = Field(min_length=1, max_length=128, examples=["student-password"])


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Token lifetime in seconds.", examples=[3600])


class CurrentUserResponse(BaseModel):
    id: str
    role: str


class ProfileUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=100, examples=["Student"])
    bio: str = Field(default="", max_length=1000, examples=["Learning Python"])


class ProfileResponse(BaseModel):
    user_id: str
    display_name: str
    bio: str
    updated_at: str | None = None


class CourseCreate(BaseModel):
    title: str = Field(min_length=3, max_length=160, examples=["Python basics"])
    description: str = Field(min_length=1, max_length=5000, examples=["An introduction to Python."])


class CourseUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=160)
    description: str | None = Field(default=None, min_length=1, max_length=5000)


class CourseResponse(BaseModel):
    id: int
    title: str
    description: str
    instructor_id: str
    created_at: str
    lesson_count: int = 0


class LessonCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160, examples=["Variables and types"])
    content: str = Field(default="", max_length=20000, examples=["Lesson text."])


class LessonResponse(BaseModel):
    id: int
    course_id: int
    title: str
    content: str
    position: int
    created_at: str


class EnrollmentCreate(BaseModel):
    course_id: BodyId = Field(examples=[1])


class EnrollmentResponse(BaseModel):
    id: int
    user_id: str
    course_id: int
    created_at: str


class ProgressUpdate(BaseModel):
    course_id: BodyId = Field(examples=[1])
    lesson_id: str = Field(min_length=1, max_length=100, description="ID of a lesson in this course.", examples=["1"])
    completed: bool = Field(examples=[True])


class ProgressResponse(BaseModel):
    id: int
    user_id: str
    course_id: int
    lesson_id: str
    completed: bool
    updated_at: str


class NotificationResponse(BaseModel):
    id: int
    message: str
    created_at: str


class DashboardCourse(BaseModel):
    course_id: int
    title: str | None = Field(description="Null when the Course Service is unavailable.")
    enrolled_at: str
    lesson_count: int | None
    completed_lessons: int | None = Field(description="Null when the Progress Service is unavailable.")
    progress_percent: int | None


class DashboardResponse(BaseModel):
    profile: ProfileResponse | None
    courses: list[DashboardCourse] | None
    notifications: list[NotificationResponse] | None
    unavailable_services: list[str] = Field(description="Services whose data is missing from this response.")


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_settings()  # fail fast on invalid configuration
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Learn Platform API Gateway",
    version="1.0.0",
    description=(
        "REST entry point for the six Learn Platform services. Each endpoint below includes "
        "its request and response schema. Use the Authorize button to enter a bearer token "
        "for protected routes. Register and log in without authorization first."
    ),
    openapi_tags=[
        {"name": "Operations", "description": "Gateway health and readiness."},
        {"name": "Authentication", "description": "Register an account and obtain a JWT access token."},
        {"name": "Profiles", "description": "Read and update the signed-in student's profile."},
        {"name": "Courses", "description": "Browse courses; administrators can create and edit them."},
        {"name": "Enrollments", "description": "Enroll in courses and view your enrollments."},
        {"name": "Progress", "description": "Track lesson completion for an enrolled course."},
        {"name": "Dashboard", "description": "Data aggregated from several services in one request."},
        {"name": "Notifications", "description": "Read asynchronous enrollment notifications."},
    ],
)
# Added last = runs first: rejected requests are logged and get a request ID too.
install_gateway_policy(app, logger)
install_request_logging(app, "api-gateway")
install_error_handlers(app, "api-gateway")


@app.get("/health", response_model=HealthResponse, tags=["Operations"], summary="Gateway liveness")
def health():
    return {"status": "ok", "service": "api-gateway"}


@app.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness of all services",
    tags=["Operations"],
    responses={503: {"model": ReadinessResponse, "description": "At least one service is unavailable."}},
)
async def ready():
    status = {}
    async with httpx.AsyncClient(timeout=2) as client:
        for service in SERVICES:
            try:
                response = await client.get(f"{_base_url(service)}/ready")
                status[service] = "ready" if response.is_success else "unavailable"
            except httpx.HTTPError:
                status[service] = "unavailable"
    return Response(
        content=json.dumps(
            {
                "status": "ready" if all(value == "ready" for value in status.values()) else "degraded",
                "services": status,
            }
        ),
        media_type="application/json",
        status_code=200 if all(value == "ready" for value in status.values()) else 503,
    )


@app.post(
    "/api/auth/register",
    response_model=RegisterResponse,
    status_code=201,
    tags=["Authentication"],
    summary="Register a student account",
    description="Public endpoint. New accounts are always assigned the student role.",
    responses={
        **errors(422, 429, 502, 503, 504),
        409: {"model": ErrorResponse, "description": "An account with this email already exists."},
    },
)
async def register(payload: RegisterRequest, request: Request):
    return await _proxy("auth", "register", request, body=payload.model_dump_json().encode())


@app.post(
    "/api/auth/login",
    response_model=LoginResponse,
    tags=["Authentication"],
    summary="Log in and obtain an access token",
    responses={
        **errors(422, 429, 502, 503, 504),
        401: {"model": ErrorResponse, "description": "Email or password is incorrect."},
    },
)
async def login(payload: LoginRequest, request: Request):
    return await _proxy("auth", "login", request, body=payload.model_dump_json().encode())


@app.get(
    "/api/auth/me",
    response_model=CurrentUserResponse,
    tags=["Authentication"],
    summary="Get the current account identity",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 429, 502, 504),
)
async def current_account(request: Request):
    return await _proxy("auth", "me", request)


@app.get(
    "/api/users/profiles/me",
    response_model=ProfileResponse,
    tags=["Profiles"],
    summary="Get the current student's profile",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 429, 502, 503, 504),
)
async def get_profile(request: Request):
    return await _proxy("users", "profiles/me", request)


@app.put(
    "/api/users/profiles/me",
    response_model=ProfileResponse,
    tags=["Profiles"],
    summary="Create or update the current student's profile",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 422, 429, 502, 503, 504),
)
async def update_profile(payload: ProfileUpdate, request: Request):
    return await _proxy("users", "profiles/me", request, body=payload.model_dump_json().encode())


@app.get(
    "/api/courses/courses",
    response_model=list[CourseResponse],
    tags=["Courses"],
    summary="List courses",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 422, 429, 502, 503, 504),
)
async def list_courses(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=SQLITE_MAX_INT),
):
    return await _proxy("courses", "courses", request, params={"limit": limit, "offset": offset})


@app.get(
    "/api/courses/courses/{course_id}",
    response_model=CourseResponse,
    tags=["Courses"],
    summary="Get a course",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 404, 422, 429, 502, 503, 504),
)
async def get_course(course_id: PathId, request: Request):
    return await _proxy("courses", f"courses/{course_id}", request)


@app.post(
    "/api/courses/courses",
    response_model=CourseResponse,
    status_code=201,
    tags=["Courses"],
    summary="Create a course",
    description="Administrator only.",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 403, 422, 429, 502, 503, 504),
)
async def create_course(payload: CourseCreate, request: Request):
    return await _proxy("courses", "courses", request, body=payload.model_dump_json().encode())


@app.patch(
    "/api/courses/courses/{course_id}",
    response_model=CourseResponse,
    tags=["Courses"],
    summary="Update a course",
    description="Administrator only. Provide at least one of title or description.",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(400, 401, 403, 404, 422, 429, 502, 503, 504),
)
async def update_course(course_id: PathId, payload: CourseUpdate, request: Request):
    return await _proxy(
        "courses",
        f"courses/{course_id}",
        request,
        body=payload.model_dump_json(exclude_unset=True).encode(),
    )


@app.get(
    "/api/courses/courses/{course_id}/lessons",
    response_model=list[LessonResponse],
    tags=["Courses"],
    summary="List lessons of a course",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 404, 422, 429, 502, 503, 504),
)
async def list_lessons(course_id: PathId, request: Request):
    return await _proxy("courses", f"courses/{course_id}/lessons", request)


@app.post(
    "/api/courses/courses/{course_id}/lessons",
    response_model=LessonResponse,
    status_code=201,
    tags=["Courses"],
    summary="Add a lesson to a course",
    description="Administrator only. The lesson is appended after the existing lessons.",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 403, 404, 422, 429, 502, 503, 504),
)
async def create_lesson(course_id: PathId, payload: LessonCreate, request: Request):
    return await _proxy(
        "courses",
        f"courses/{course_id}/lessons",
        request,
        body=payload.model_dump_json().encode(),
    )


@app.post(
    "/api/enrollments/enrollments",
    response_model=EnrollmentResponse,
    status_code=201,
    tags=["Enrollments"],
    summary="Enroll in a course",
    description="The course must exist. A notification is published asynchronously after enrollment.",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 404, 409, 422, 429, 502, 503, 504),
)
async def create_enrollment(payload: EnrollmentCreate, request: Request):
    return await _proxy(
        "enrollments",
        "enrollments",
        request,
        body=payload.model_dump_json().encode(),
    )


@app.get(
    "/api/enrollments/enrollments",
    response_model=list[EnrollmentResponse],
    tags=["Enrollments"],
    summary="List the current student's enrollments",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 429, 502, 503, 504),
)
async def list_enrollments(request: Request):
    return await _proxy("enrollments", "enrollments", request)


@app.put(
    "/api/progress/progress",
    response_model=ProgressResponse,
    tags=["Progress"],
    summary="Create or update lesson progress",
    description="The current student must be enrolled in the course.",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 403, 404, 422, 429, 502, 503, 504),
)
async def update_progress(payload: ProgressUpdate, request: Request):
    return await _proxy("progress", "progress", request, body=payload.model_dump_json().encode())


@app.get(
    "/api/progress/progress/{course_id}",
    response_model=list[ProgressResponse],
    tags=["Progress"],
    summary="List lesson progress for a course",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 422, 429, 502, 503, 504),
)
async def get_progress(course_id: PathId, request: Request):
    return await _proxy("progress", f"progress/{course_id}", request)


@app.get(
    "/api/notifications/notifications/me",
    response_model=list[NotificationResponse],
    tags=["Notifications"],
    summary="List the current student's notifications",
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 429, 502, 503, 504),
)
async def list_notifications(request: Request):
    return await _proxy("notifications", "notifications/me", request)


@app.get(
    "/api/dashboard",
    response_model=DashboardResponse,
    tags=["Dashboard"],
    summary="Profile, courses with progress and notifications in one response",
    description=(
        "Aggregates the User, Enrollment, Course, Progress and Notification services. If some of them "
        "are unavailable, the rest is still returned and they are listed in `unavailable_services`."
    ),
    dependencies=[Depends(bearer_scheme)],
    responses=errors(401, 429, 502),
)
async def dashboard(request: Request):
    headers = {
        "Authorization": request.headers["Authorization"],
        "X-Request-ID": getattr(request.state, "request_id", ""),
    }
    unavailable: set[str] = set()
    slots = asyncio.Semaphore(DASHBOARD_CONCURRENCY)

    async with httpx.AsyncClient(timeout=get_settings().dashboard_timeout_seconds) as client:

        async def fetch(service: str, path: str) -> Any:
            try:
                async with slots:
                    response = await client.get(f"{_base_url(service)}/{path}", headers=headers)
                if response.status_code == 200:
                    return response.json()
                logger.error("Dashboard call rejected", extra={"fields": {"upstream": service, "status": response.status_code}})
            except (httpx.HTTPError, ValueError) as error:
                logger.error("Dashboard call failed", extra={"fields": {"upstream": service, "error_type": type(error).__name__}})
            unavailable.add(service)
            return None

        async def course_summary(enrollment: dict) -> dict:
            course_id = enrollment["course_id"]
            course, progress = await asyncio.gather(
                fetch("courses", f"courses/{course_id}"), fetch("progress", f"progress/{course_id}")
            )
            total = course["lesson_count"] if course else None
            done = sum(1 for item in progress if item["completed"]) if progress is not None else None
            percent = None
            if total is not None and done is not None:
                percent = round(100 * done / total) if total else 0
            return {
                "course_id": course_id,
                "title": course["title"] if course else None,
                "enrolled_at": enrollment["created_at"],
                "lesson_count": total,
                "completed_lessons": done,
                "progress_percent": percent,
            }

        profile, enrollments, notifications = await asyncio.gather(
            fetch("users", "profiles/me"),
            fetch("enrollments", "enrollments"),
            fetch("notifications", "notifications/me"),
        )
        courses = None
        if enrollments is not None:
            courses = await asyncio.gather(*(course_summary(item) for item in enrollments))

    if profile is None and enrollments is None and notifications is None:
        raise HTTPException(status_code=502, detail="Backend service is unavailable")
    return {
        "profile": profile,
        "courses": courses,
        "notifications": notifications,
        "unavailable_services": sorted(unavailable),
    }


async def proxy_root(service: str, request: Request):
    return await _proxy(service, "", request)


async def proxy_path(service: str, path: str, request: Request):
    return await _proxy(service, path, request)


for method in ALLOWED_METHODS:
    app.add_api_route(
        "/api/{service}",
        proxy_root,
        methods=[method],
        name=f"proxy_root_{method.lower()}",
        include_in_schema=False,
    )
    app.add_api_route(
        "/api/{service}/{path:path}",
        proxy_path,
        methods=[method],
        name=f"proxy_path_{method.lower()}",
        include_in_schema=False,
    )


def _base_url(service: str) -> str:
    return os.getenv(SERVICES[service], f"http://{service}-service:8000")


async def _proxy(
    service: str,
    path: str,
    request: Request,
    *,
    body: bytes | None = None,
    params: dict[str, int] | None = None,
) -> Response:
    if service not in SERVICES:
        return Response(
            content='{"detail":"Unknown service"}',
            status_code=404,
            media_type="application/json",
        )
    url = f"{_base_url(service)}/"
    if path:
        url += path
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in HOP_BY_HOP_HEADERS and key.lower() != "host"
    }
    headers["X-Request-ID"] = getattr(request.state, "request_id", "")
    try:
        async with httpx.AsyncClient(timeout=get_settings().upstream_timeout_seconds) as client:
            upstream = await client.request(
                request.method,
                url,
                params=params if params is not None else request.query_params,
                content=body if body is not None else await request.body(),
                headers=headers,
            )
    except httpx.TimeoutException:
        logger.error("Backend call timed out", extra={"fields": {"upstream": service}})
        return Response(
            content='{"detail":"Backend service timed out"}',
            status_code=504,
            media_type="application/json",
        )
    except httpx.HTTPError as error:
        logger.error(
            "Backend call failed", extra={"fields": {"upstream": service, "error_type": type(error).__name__}}
        )
        return Response(
            content='{"detail":"Backend service is unavailable"}',
            status_code=502,
            media_type="application/json",
        )
    response_headers = {
        key: value for key, value in upstream.headers.items() if key.lower() not in HOP_BY_HOP_HEADERS
    }
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=response_headers,
    )
