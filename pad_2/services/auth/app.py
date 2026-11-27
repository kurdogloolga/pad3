import sqlite3
import uuid
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, EmailStr, Field

from services.auth.config import get_settings
from shared.api_docs import HealthResponse, ReadyResponse, errors
from shared.database import connect, initialize
from shared.error_handling import install_error_handlers
from shared.observability import configure_logging, install_request_logging
from shared.security import create_token, current_user, hash_password, verify_password

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student', 'admin')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

logger = configure_logging("auth-service")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    initialize(SCHEMA)
    with connect() as connection:
        exists = connection.execute("SELECT 1 FROM accounts WHERE email = ?", (settings.admin_email,)).fetchone()
        if not exists:
            connection.execute(
                "INSERT INTO accounts (id, email, password_hash, role) VALUES (?, ?, ?, 'admin')",
                (str(uuid.uuid4()), settings.admin_email, hash_password(settings.admin_password)),
            )
            logger.info("Administrator account created")
    yield


app = FastAPI(title="Auth Service", version="1.0.0", description="Registration, login, and JWT identity.")
app.router.lifespan_context = lifespan
install_request_logging(app, "auth-service")
install_error_handlers(app, "auth-service")


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class AccountResponse(BaseModel):
    id: str
    email: EmailStr
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    expires_in: int = Field(description="Token lifetime in seconds.")


class IdentityResponse(BaseModel):
    id: str
    role: str


@app.get("/health", response_model=HealthResponse, tags=["Operations"], summary="Liveness")
def health():
    return {"status": "ok", "service": "auth-service"}


@app.get("/ready", response_model=ReadyResponse, tags=["Operations"], summary="Readiness", responses=errors(503))
def ready():
    with connect() as connection:
        # Reads the file, unlike a bare SELECT 1.
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    return {"status": "ready"}


@app.post(
    "/register",
    status_code=201,
    response_model=AccountResponse,
    tags=["Authentication"],
    summary="Register a student account",
    responses=errors(409, 422, 503),
)
def register(payload: RegisterRequest):
    email = str(payload.email).lower()
    user_id = str(uuid.uuid4())
    try:
        with connect() as connection:
            connection.execute(
                "INSERT INTO accounts (id, email, password_hash, role) VALUES (?, ?, ?, 'student')",
                (user_id, email, hash_password(payload.password)),
            )
    except sqlite3.IntegrityError as error:
        logger.warning("Registration rejected: email already registered")
        raise HTTPException(status_code=409, detail="An account with this email already exists") from error
    logger.info("Account registered", extra={"fields": {"user_id": user_id}})
    return {"id": user_id, "email": email, "role": "student"}


@app.post(
    "/login",
    response_model=TokenResponse,
    tags=["Authentication"],
    summary="Log in and obtain an access token",
    responses=errors(401, 422, 503),
)
def login(payload: LoginRequest):
    email = str(payload.email).lower()
    with connect() as connection:
        account = connection.execute(
            "SELECT id, email, password_hash, role FROM accounts WHERE email = ?", (email,)
        ).fetchone()
    if account is None or not verify_password(payload.password, account["password_hash"]):
        logger.warning("Login failed", extra={"fields": {"user_id": account["id"] if account else None}})
        raise HTTPException(status_code=401, detail="Invalid email or password")
    ttl = get_settings().token_ttl_seconds
    logger.info("Login succeeded", extra={"fields": {"user_id": account["id"], "role": account["role"]}})
    return {
        "access_token": create_token(account["id"], account["role"], ttl),
        "token_type": "bearer",
        "expires_in": ttl,
    }


@app.get(
    "/me",
    response_model=IdentityResponse,
    tags=["Authentication"],
    summary="Get the current account identity",
    responses=errors(401),
)
def me(user: Annotated[dict, Depends(current_user)]):
    return {"id": user["sub"], "role": user["role"]}
