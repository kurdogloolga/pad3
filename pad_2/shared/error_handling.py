import sqlite3

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from shared.observability import configure_logging


def install_error_handlers(app: FastAPI, service: str) -> None:
    logger = configure_logging(service)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, error: RequestValidationError):
        # The submitted value is left out: it may be a password, or a value JSON cannot represent (NaN).
        detail = [
            {"loc": list(item["loc"]), "msg": item["msg"].encode("utf-8", "replace").decode(), "type": item["type"]}
            for item in error.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": detail})

    @app.exception_handler(sqlite3.Error)
    async def handle_database_error(request: Request, error: sqlite3.Error):
        request_id = getattr(request.state, "request_id", "")
        logger.error(
            "Database operation failed",
            extra={"request_id": request_id, "fields": {"error_type": type(error).__name__}},
        )
        return JSONResponse(
            status_code=503,
            content={"detail": "Database temporarily unavailable"},
            headers={"X-Request-ID": request_id},
        )


def upstream_unavailable(service_name: str, error: httpx.HTTPError) -> HTTPException:
    """Map a failed call to a dependent service: timeout → 504, any other transport error → 502."""
    if isinstance(error, httpx.TimeoutException):
        return HTTPException(status_code=504, detail=f"{service_name} timed out")
    return HTTPException(status_code=502, detail=f"{service_name} is unavailable")
