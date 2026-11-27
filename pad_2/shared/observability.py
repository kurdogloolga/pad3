import contextvars
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

# IDs from clients end up in logs and events, so only short plain values are accepted.
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
_request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")


def current_request_id() -> str:
    """Request ID of the request being handled (empty outside a request)."""
    return _request_id.get()


class JsonFormatter(logging.Formatter):
    """Formats every record as one JSON line with the mandatory log fields."""

    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "service": self.service,
            "level": record.levelname,
            "request_id": getattr(record, "request_id", None) or _request_id.get(),
            "message": record.getMessage(),
        }
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["error_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging(service: str) -> logging.Logger:
    logger = logging.getLogger(service)
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    logger.setLevel(level if level in logging.getLevelNamesMapping() else logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter(service))
        logger.addHandler(handler)
        # Uvicorn's own startup/error messages use the same JSON format.
        for name in ("uvicorn", "uvicorn.error"):
            server_logger = logging.getLogger(name)
            server_handler = logging.StreamHandler()
            server_handler.setFormatter(JsonFormatter(service))
            server_logger.handlers = [server_handler]
            server_logger.propagate = False
            server_logger.setLevel(logger.level)
    return logger


def install_request_logging(app: FastAPI, service: str) -> None:
    logger = configure_logging(service)

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", "")
        if not _VALID_REQUEST_ID.fullmatch(request_id):
            request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        token = _request_id.set(request_id)
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                # The traceback stays in the log; the caller gets a generic JSON error.
                logger.exception("Unhandled request error")
                response = JSONResponse(status_code=500, content={"detail": "Internal server error"})
            response.headers["X-Request-ID"] = request_id
            logger.log(
                logging.INFO if response.status_code < 500 else logging.ERROR,
                f"{request.method} {request.url.path} {response.status_code}",
                extra={"fields": {"duration_ms": round((time.perf_counter() - started) * 1000, 2)}},
            )
            return response
        finally:
            _request_id.reset(token)
