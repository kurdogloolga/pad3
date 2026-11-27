import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import gateway.app as gateway
import gateway.policy as policy
import services.auth.app as auth_module
import services.courses.app as course_module
import services.enrollments.app as enrollment_module
import services.notifications.app as notification_module
import services.progress.app as progress_module
import services.users.app as user_module
from shared.security import create_token

MODULES = [auth_module, user_module, course_module, enrollment_module, progress_module, notification_module]
JSON = {"Content-Type": "application/json"}


@pytest.fixture(autouse=True)
def environment(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "service.db"))
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.delenv("RABBITMQ_HOST", raising=False)
    monkeypatch.setattr(enrollment_module, "_publish_outbox", lambda: None)
    policy.limiter.clear()
    yield
    policy.limiter.clear()


def auth(role="student"):
    return {"Authorization": f"Bearer {create_token('user-1', role)}"}


@pytest.mark.parametrize("value", [b"NaN", b"1e999", b"-Infinity", b'"\\ud800"', b"null", b"[]", b"{}"])
def test_unrepresentable_values_are_422_in_service_and_gateway(value):
    body = b'{"course_id": ' + value + b"}"
    with TestClient(enrollment_module.app) as client:
        assert client.post("/enrollments", content=body, headers={**auth(), **JSON}).status_code == 422
    with TestClient(gateway.app) as client:
        response = client.post("/api/enrollments/enrollments", content=body, headers={**auth(), **JSON})
        assert response.status_code == 422
        assert set(response.json()["detail"][0]) == {"loc", "msg", "type"}


@pytest.mark.parametrize("body", [b'{"title": "abc\\ud800", "description": "d"}', b"{bad", b""])
def test_broken_json_and_text_are_422(body):
    with TestClient(course_module.app) as client:
        assert client.post("/courses", content=body, headers={**auth("admin"), **JSON}).status_code == 422


def test_validation_error_does_not_echo_password():
    with TestClient(gateway.app) as client:
        response = client.post("/api/auth/register", json={"email": "a@example.com", "password": "secret1"})
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["body", "password"]
        assert "secret1" not in response.text


@pytest.mark.parametrize("module", MODULES, ids=lambda module: module.__name__.split(".")[1])
def test_ready_reports_unreadable_database(monkeypatch, tmp_path, module):
    with TestClient(module.app) as client:
        assert client.get("/ready").status_code == 200
        broken = tmp_path / "broken.db"
        broken.write_bytes(b"this is not a database" * 500)
        monkeypatch.setenv("DB_PATH", str(broken))
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json() == {"detail": "Database temporarily unavailable"}


def test_locked_database_returns_503_within_configured_timeout(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_TIMEOUT_SECONDS", "0.3")
    with TestClient(user_module.app) as client:
        lock = sqlite3.connect(tmp_path / "service.db", isolation_level=None)
        try:
            lock.execute("BEGIN EXCLUSIVE")
            started = time.perf_counter()
            response = client.put("/profiles/me", json={"display_name": "A"}, headers=auth())
        finally:
            lock.close()
    assert response.status_code == 503
    assert time.perf_counter() - started < 3


def test_unavailable_database_directory_returns_503(monkeypatch, tmp_path):
    with TestClient(user_module.app) as client:
        blocker = tmp_path / "file"
        blocker.write_text("x")
        monkeypatch.setenv("DB_PATH", str(blocker / "sub" / "users.db"))
        assert client.get("/profiles/me", headers=auth()).status_code == 503


def test_nginx_returns_json_for_its_own_errors():
    config = (Path(__file__).resolve().parents[1] / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    for code in (413, 502, 504):
        assert f"error_page {code} @api_" in config
        assert f"return {code} '{{\"detail\":" in config
