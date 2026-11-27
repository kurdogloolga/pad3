import threading
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from services.notifications.config import get_settings
from shared.api_docs import HealthResponse, ReadyResponse, errors
from shared.database import connect, initialize
from shared.error_handling import install_error_handlers
from shared.events import InvalidEventError, consume_events
from shared.observability import configure_logging, install_request_logging
from shared.security import current_user

SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

logger = configure_logging("notification-service")
stop_worker = threading.Event()


def _save_event(event: dict):
    if not isinstance(event, dict):
        raise InvalidEventError("Event must be a JSON object")
    log_context = {"request_id": event.get("request_id", ""), "fields": {"event_id": event.get("event_id")}}
    if event.get("event_type") != "enrollment.created":
        logger.warning("Ignoring unsupported event type: %s", event.get("event_type"), extra=log_context)
        return
    for field in ("event_id", "user_id", "course_title"):
        if not isinstance(event.get(field), str) or not event[field]:
            raise InvalidEventError(f"Event field '{field}' is missing or invalid")
    with connect() as connection:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO notifications (event_id, user_id, message) VALUES (?, ?, ?)",
            (
                event["event_id"],
                event["user_id"],
                f"Вы записались на курс: {event['course_title']}",
            ),
        )
    if cursor.rowcount:
        logger.info("Notification stored", extra=log_context)
    else:
        logger.info("Duplicate event ignored", extra=log_context)


def _consume():
    while not stop_worker.is_set():
        try:
            consume_events(_save_event, logger)
        except Exception:
            if not stop_worker.is_set():
                logger.exception("Notification event consumer disconnected; retrying shortly")
                stop_worker.wait(get_settings().consumer_retry_seconds)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    initialize(SCHEMA)
    stop_worker.clear()
    if settings.rabbitmq_host:
        threading.Thread(target=_consume, name="notification-consumer", daemon=True).start()
    yield
    stop_worker.set()


app = FastAPI(title="Notification Service", version="1.0.0", description="Asynchronous enrollment notifications.")
app.router.lifespan_context = lifespan
install_request_logging(app, "notification-service")
install_error_handlers(app, "notification-service")


class NotificationResponse(BaseModel):
    id: int
    message: str
    created_at: str


@app.get("/health", response_model=HealthResponse, tags=["Operations"], summary="Liveness")
def health():
    return {"status": "ok", "service": "notification-service"}


@app.get("/ready", response_model=ReadyResponse, tags=["Operations"], summary="Readiness", responses=errors(503))
def ready():
    with connect() as connection:
        # Reads the file, unlike a bare SELECT 1.
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    return {"status": "ready"}


@app.get(
    "/notifications/me",
    response_model=list[NotificationResponse],
    tags=["Notifications"],
    summary="List the current user's notifications",
    responses=errors(401, 503),
)
def my_notifications(user: Annotated[dict, Depends(current_user)]):
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, message, created_at FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user["sub"], get_settings().notifications_limit),
        ).fetchall()
    return [dict(row) for row in rows]
