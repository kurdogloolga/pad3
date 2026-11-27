from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field, StringConstraints

from services.users.config import get_settings
from shared.api_docs import HealthResponse, ReadyResponse, errors
from shared.database import connect, initialize
from shared.error_handling import install_error_handlers
from shared.observability import configure_logging, install_request_logging
from shared.security import current_user

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    user_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

logger = configure_logging("user-service")


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_settings()  # fail fast on invalid configuration
    initialize(SCHEMA)
    yield


app = FastAPI(title="User Service", version="1.0.0", description="Student profile management.")
app.router.lifespan_context = lifespan
install_request_logging(app, "user-service")
install_error_handlers(app, "user-service")


class ProfileUpdate(BaseModel):
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    bio: str = Field(default="", max_length=1000)


class ProfileResponse(BaseModel):
    user_id: str
    display_name: str
    bio: str
    updated_at: str | None = None


@app.get("/health", response_model=HealthResponse, tags=["Operations"], summary="Liveness")
def health():
    return {"status": "ok", "service": "user-service"}


@app.get("/ready", response_model=ReadyResponse, tags=["Operations"], summary="Readiness", responses=errors(503))
def ready():
    with connect() as connection:
        # Reads the file, unlike a bare SELECT 1.
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    return {"status": "ready"}


@app.get(
    "/profiles/me",
    response_model=ProfileResponse,
    tags=["Profiles"],
    summary="Get the current user's profile",
    responses=errors(401, 503),
)
def get_profile(user: Annotated[dict, Depends(current_user)]):
    with connect() as connection:
        row = connection.execute("SELECT * FROM profiles WHERE user_id = ?", (user["sub"],)).fetchone()
    if row is None:
        return {"user_id": user["sub"], "display_name": "", "bio": ""}
    return dict(row)


@app.put(
    "/profiles/me",
    response_model=ProfileResponse,
    tags=["Profiles"],
    summary="Create or update the current user's profile",
    responses=errors(401, 422, 503),
)
def update_profile(payload: ProfileUpdate, user: Annotated[dict, Depends(current_user)]):
    with connect() as connection:
        connection.execute(
            """INSERT INTO profiles (user_id, display_name, bio, updated_at)
               VALUES (?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(user_id) DO UPDATE SET
               display_name = excluded.display_name, bio = excluded.bio,
               updated_at = CURRENT_TIMESTAMP""",
            (user["sub"], payload.display_name, payload.bio),
        )
        row = connection.execute("SELECT * FROM profiles WHERE user_id = ?", (user["sub"],)).fetchone()
    logger.info("Profile updated", extra={"fields": {"user_id": user["sub"]}})
    return dict(row)
