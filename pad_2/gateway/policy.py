"""Cross-cutting gateway rules: rate limiting, authentication and authorization.

Services still validate the token themselves, so the gateway is not the only line of defence.
"""

import asyncio
import logging
import math
import socket
import time
from collections import deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from gateway.config import get_settings
from shared.security import decode_token

PUBLIC_ENDPOINTS = {("POST", "/api/auth/register"), ("POST", "/api/auth/login")}
# Service prefixes whose every non-GET request needs the administrator role.
ADMIN_WRITE_SERVICES = {"courses"}
WINDOW_SECONDS = 60
MAX_TRACKED_CLIENTS = 10_000
PROXY_CACHE_SECONDS = 30


class RateLimiter:
    """Sliding one-minute window, kept in memory of the single gateway process."""

    def __init__(self):
        self._hits: dict[str, deque[float]] = {}

    def clear(self) -> None:
        self._hits.clear()

    def retry_after(self, key: str, limit: int) -> int | None:
        """Register a request; return seconds to wait if the limit is exceeded."""
        now = time.monotonic()
        if len(self._hits) >= MAX_TRACKED_CLIENTS and key not in self._hits:
            self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > now - WINDOW_SECONDS}
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= limit:
            return max(1, math.ceil(hits[0] + WINDOW_SECONDS - now))
        hits.append(now)
        return None


limiter = RateLimiter()
_proxy_cache: tuple[float, frozenset[str]] = (-math.inf, frozenset())


async def _trusted_proxy_addresses(host: str) -> frozenset[str]:
    global _proxy_cache
    if not host:
        return frozenset()
    if time.monotonic() - _proxy_cache[0] > PROXY_CACHE_SECONDS:
        try:
            found = await asyncio.get_running_loop().getaddrinfo(host, None, family=socket.AF_INET)
            addresses = frozenset(item[4][0] for item in found)
        except OSError:
            addresses = frozenset()
        _proxy_cache = (time.monotonic(), addresses)
    return _proxy_cache[1]


async def _client_address(request: Request, trusted_proxy_host: str) -> str:
    peer = request.client.host if request.client else "unknown"
    # Only our own nginx may state the client address; from anyone else the header could be forged.
    if peer in await _trusted_proxy_addresses(trusted_proxy_host):
        return request.headers.get("X-Real-IP") or peer
    return peer


def _authenticate(request: Request) -> dict:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="Bearer token required")
    return decode_token(token.strip())


def install_gateway_policy(app: FastAPI, logger: logging.Logger) -> None:
    @app.middleware("http")
    async def enforce_policy(request: Request, call_next):
        path = request.scope["path"]
        if not path.startswith("/api/"):
            return await call_next(request)
        settings = get_settings()
        public = (request.method, path) in PUBLIC_ENDPOINTS
        user, auth_error = None, None
        if not public:
            try:
                user = _authenticate(request)
            except HTTPException as error:
                auth_error = error

        if user is not None:
            key, limit = f"user:{user['sub']}", settings.rate_limit_per_minute
        else:
            address = await _client_address(request, settings.trusted_proxy_host)
            key = f"{'auth' if public else 'ip'}:{address}"
            limit = settings.auth_rate_limit_per_minute if public else settings.rate_limit_per_minute
        wait = limiter.retry_after(key, limit)
        if wait is not None:
            logger.warning("Rate limit exceeded", extra={"fields": {"client": key, "path": path}})
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests"},
                headers={"Retry-After": str(wait)},
            )

        if auth_error is not None:
            logger.warning("Authentication rejected", extra={"fields": {"path": path}})
            return JSONResponse(
                status_code=auth_error.status_code,
                content={"detail": auth_error.detail},
                headers={"WWW-Authenticate": "Bearer"},
            )
        service = path.split("/")[2]
        if user and service in ADMIN_WRITE_SERVICES and request.method != "GET" and user["role"] != "admin":
            logger.warning("Authorization rejected", extra={"fields": {"path": path, "user_id": user["sub"]}})
            return JSONResponse(status_code=403, content={"detail": "Administrator role required"})
        return await call_next(request)
