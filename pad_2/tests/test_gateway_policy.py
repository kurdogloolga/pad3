import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import gateway.app as gateway
import gateway.policy as policy
from shared.config import ConfigurationError
from shared.security import create_token


class Backend:
    """Replaces httpx.AsyncClient: records calls and answers from a path → response table."""

    def __init__(self):
        self.calls = []
        self.responses = {}

    def __call__(self, **_):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get(self, url, **kwargs):
        return await self.request("GET", url, **kwargs)

    async def request(self, method, url, **_):
        path = httpx.URL(url).path
        self.calls.append((method, path))
        answer = self.responses.get(path, [])
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(200, json=answer)


@pytest.fixture
def backend(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    fake = Backend()
    monkeypatch.setattr(httpx, "AsyncClient", fake)
    policy.limiter.clear()
    yield fake
    policy.limiter.clear()


@pytest.fixture
def client(backend):
    with TestClient(gateway.app) as test_client:
        yield test_client


def auth(role="student", user="student-1"):
    return {"Authorization": f"Bearer {create_token(user, role)}"}


COURSE = {"title": "Python", "description": "d"}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer bad"}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer "}],
)
@pytest.mark.parametrize("path", ["/api/courses/courses", "/api/users/anything", "/api/dashboard"])
def test_unauthenticated_requests_never_reach_services(client, backend, headers, path):
    response = client.get(path, headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.headers["X-Request-ID"]
    assert backend.calls == []


def test_expired_token_is_rejected(client, backend):
    token = create_token("student-1", "student", expires_in=-1)
    assert client.get("/api/courses/courses", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert backend.calls == []


def test_public_and_operational_endpoints_do_not_need_a_token(client, backend):
    assert client.post("/api/auth/login", json={"email": "a@example.com", "password": "x"}).status_code == 200
    assert client.get("/health").status_code == 200
    assert client.get("/openapi.json").status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/courses/courses"),
        ("PATCH", "/api/courses/courses/1"),
        ("POST", "/api/courses/courses/1/lessons"),
        ("DELETE", "/api/courses/courses/1"),
    ],
)
def test_course_changes_require_administrator(client, backend, method, path):
    response = client.request(method, path, json=COURSE, headers=auth())
    assert response.status_code == 403
    assert backend.calls == []
    assert client.request(method, path, json=COURSE, headers=auth("admin")).status_code == 200
    assert backend.calls


def test_login_attempts_are_limited_with_retry_after(client, monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MINUTE", "3")
    body = {"email": "a@example.com", "password": "x"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    limited = client.post("/api/auth/login", json=body)
    assert limited.json() == {"detail": "Too many requests"}
    assert 1 <= int(limited.headers["Retry-After"]) <= 60
    # Signed-in users and health checks have their own budget.
    assert client.get("/api/courses/courses", headers=auth()).status_code == 200
    assert client.get("/health").status_code == 200


def test_limit_is_counted_per_user(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    first = [client.get("/api/courses/courses", headers=auth()).status_code for _ in range(3)]
    assert first == [200, 200, 429]
    assert client.get("/api/courses/courses", headers=auth(user="student-2")).status_code == 200


def test_limit_window_slides(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(policy, "time", SimpleNamespace(monotonic=lambda: now[0]))
    limiter = policy.RateLimiter()
    assert limiter.retry_after("k", 1) is None
    now[0] += 20
    assert limiter.retry_after("k", 1) == 40
    now[0] += 41
    assert limiter.retry_after("k", 1) is None


@pytest.mark.parametrize(("proxies", "allowed"), [(frozenset(), 2), (frozenset({"testclient"}), 4)])
def test_real_ip_header_is_trusted_only_from_own_proxy(client, monkeypatch, proxies, allowed):
    async def addresses(_):
        return proxies

    monkeypatch.setattr(policy, "_trusted_proxy_addresses", addresses)
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MINUTE", "2")
    body = {"email": "a@example.com", "password": "x"}
    codes = [
        client.post("/api/auth/login", json=body, headers={"X-Real-IP": f"10.0.0.{number}"}).status_code
        for number in range(4)
    ]
    assert codes.count(200) == allowed


def dashboard_data(backend):
    backend.responses = {
        "/profiles/me": {"user_id": "student-1", "display_name": "Student", "bio": ""},
        "/enrollments": [{"id": 1, "user_id": "student-1", "course_id": 7, "created_at": "2026-01-01"}],
        "/notifications/me": [{"id": 1, "message": "hi", "created_at": "2026-01-01"}],
        "/courses/7": {"id": 7, "title": "Python", "lesson_count": 4},
        "/progress/7": [{"completed": True}, {"completed": False}],
    }


def test_dashboard_aggregates_services(client, backend):
    dashboard_data(backend)
    response = client.get("/api/dashboard", headers=auth())
    assert response.status_code == 200
    data = response.json()
    assert data["profile"]["display_name"] == "Student"
    assert data["courses"] == [
        {
            "course_id": 7,
            "title": "Python",
            "enrolled_at": "2026-01-01",
            "lesson_count": 4,
            "completed_lessons": 1,
            "progress_percent": 25,
        }
    ]
    assert len(data["notifications"]) == 1
    assert data["unavailable_services"] == []


def test_dashboard_survives_partial_outage(client, backend):
    dashboard_data(backend)
    backend.responses["/notifications/me"] = httpx.ConnectError("down")
    backend.responses["/progress/7"] = httpx.ReadTimeout("slow")
    data = client.get("/api/dashboard", headers=auth()).json()
    assert data["notifications"] is None
    assert data["courses"][0]["title"] == "Python"
    assert data["courses"][0]["progress_percent"] is None
    assert data["unavailable_services"] == ["notifications", "progress"]


def test_dashboard_returns_502_when_everything_is_down(client, backend):
    backend.responses = {
        path: httpx.ConnectError("down") for path in ("/profiles/me", "/enrollments", "/notifications/me")
    }
    response = client.get("/api/dashboard", headers=auth())
    assert response.status_code == 502
    assert "down" not in json.dumps(response.json())


def test_gateway_refuses_to_start_without_jwt_secret(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ConfigurationError, match="JWT_SECRET"):
        with TestClient(gateway.app):
            pass
