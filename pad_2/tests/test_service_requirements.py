"""Every microservice: own configuration, own error handling, own logging."""

import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

import services.auth.app as auth_module
import services.courses.app as course_module
import services.enrollments.app as enrollment_module
import services.notifications.app as notification_module
import services.progress.app as progress_module
import services.users.app as user_module
import shared.events as events
from shared.config import ConfigurationError
from shared.observability import JsonFormatter
from shared.security import create_token
from tests.test_events import FakeConnection, FakeConsumerChannel

MODULES = [
    auth_module,
    user_module,
    course_module,
    enrollment_module,
    progress_module,
    notification_module,
]
HUGE = 10**30


@pytest.fixture(autouse=True)
def service_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "service.db"))
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.delenv("RABBITMQ_HOST", raising=False)
    monkeypatch.setattr(enrollment_module, "_publish_outbox", lambda: None)


def auth(role="student"):
    return {"Authorization": f"Bearer {create_token('user-1', role)}"}


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.setFormatter(JsonFormatter("test"))
        self.lines = []

    def emit(self, record):
        self.lines.append(json.loads(self.format(record)))


@pytest.fixture
def capture():
    attached = []

    def attach(logger):
        handler = Capture()
        logger.addHandler(handler)
        attached.append((logger, handler))
        return handler

    yield attach
    for logger, handler in attached:
        logger.removeHandler(handler)


# --- configuration -----------------------------------------------------------------------------


@pytest.mark.parametrize("module", MODULES, ids=lambda module: module.__name__.split(".")[1])
@pytest.mark.parametrize(("name", "value"), [("JWT_SECRET", "short"), ("JWT_SECRET", ""), ("DB_PATH", "")])
def test_service_refuses_to_start_with_invalid_configuration(monkeypatch, module, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError, match=name):
        with TestClient(module.app):
            pass


@pytest.mark.parametrize("value", ["abc", "0", "-1", "nan", "inf"])
def test_numeric_settings_are_validated(monkeypatch, value):
    monkeypatch.setenv("HTTP_TIMEOUT_SECONDS", value)
    with pytest.raises(ConfigurationError, match="HTTP_TIMEOUT_SECONDS"):
        progress_module.get_settings()


def test_token_lifetime_is_configurable(monkeypatch):
    monkeypatch.setenv("TOKEN_TTL_SECONDS", "120")
    with TestClient(auth_module.app) as client:
        credentials = {"email": "student@example.com", "password": "student-password"}
        client.post("/register", json=credentials)
        assert client.post("/login", json=credentials).json()["expires_in"] == 120


# --- error handling ----------------------------------------------------------------------------


def test_out_of_range_numbers_are_validation_errors():
    with TestClient(course_module.app) as client:
        assert client.get(f"/courses/{HUGE}", headers=auth()).status_code == 422
        assert client.get(f"/courses?offset={HUGE}", headers=auth()).status_code == 422
    with TestClient(enrollment_module.app) as client:
        assert client.post("/enrollments", json={"course_id": HUGE}, headers=auth()).status_code == 422
        assert client.get(f"/enrollments/courses/{HUGE}/mine", headers=auth()).status_code == 422
    with TestClient(progress_module.app) as client:
        assert client.get(f"/progress/{HUGE}", headers=auth()).status_code == 422


def test_blank_and_null_text_is_rejected():
    with TestClient(course_module.app) as client:
        course = client.post("/courses", json={"title": " Python ", "description": "d"}, headers=auth("admin"))
        assert course.json()["title"] == "Python"
        blank = client.post("/courses", json={"title": "    ", "description": " "}, headers=auth("admin"))
        assert blank.status_code == 422
        for field in ("title", "description"):
            assert client.patch("/courses/1", json={field: None}, headers=auth("admin")).status_code == 422
        renamed = client.patch("/courses/1", json={"title": "Renamed"}, headers=auth("admin"))
        assert (renamed.status_code, renamed.json()["description"]) == (200, "d")
    with TestClient(user_module.app) as client:
        assert client.put("/profiles/me", json={"display_name": "  "}, headers=auth()).status_code == 422


def test_unexpected_error_is_generic_json_and_logged(monkeypatch, capture):
    log = capture(user_module.logger)

    def broken():
        raise RuntimeError("internal details")

    with TestClient(user_module.app) as client:
        monkeypatch.setattr(user_module, "connect", broken)
        response = client.get("/profiles/me", headers={**auth(), "X-Request-ID": "trace-500"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert response.headers["X-Request-ID"] == "trace-500"
    assert any(line["level"] == "ERROR" and "internal details" in line.get("exception", "") for line in log.lines)


@pytest.mark.parametrize("body", [b"not json", b"[]", b"{}", b"null"])
def test_invalid_upstream_body_returns_502(monkeypatch, body):
    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def get(self, url, headers):
            return httpx.Response(200, content=body)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    with TestClient(enrollment_module.app) as client:
        assert client.post("/enrollments", json={"course_id": 1}, headers=auth()).status_code == 502
    with TestClient(progress_module.app) as client:
        payload = {"course_id": 1, "lesson_id": "1", "completed": True}
        assert client.put("/progress", json=payload, headers=auth()).status_code == 502


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"event_type": "enrollment.created"}'])
def test_invalid_event_goes_to_dead_letter_queue_and_is_acknowledged(monkeypatch, body):
    class Channel(FakeConsumerChannel):
        def start_consuming(self):
            from types import SimpleNamespace

            self.callback(self, SimpleNamespace(delivery_tag=7), None, body)

    channel = Channel()
    monkeypatch.setattr(events, "_connection", lambda: FakeConnection(channel))

    events.consume_events(notification_module._save_event, notification_module.logger)

    assert channel.message["routing_key"] == events.DEAD_QUEUE
    assert channel.message["body"] == body
    assert channel.acknowledged == [7]
    assert channel.rejected == []


# --- logging -----------------------------------------------------------------------------------


def test_auth_users_and_courses_log_business_events(capture):
    auth_log = capture(auth_module.logger)
    with TestClient(auth_module.app) as client:
        credentials = {"email": "student@example.com", "password": "student-password"}
        client.post("/register", json=credentials)
        client.post("/register", json=credentials)
        client.post("/login", json=credentials)
        client.post("/login", json={**credentials, "password": "wrong-password"})
    messages = [line["message"] for line in auth_log.lines]
    for expected in (
        "Account registered",
        "Registration rejected: email already registered",
        "Login succeeded",
        "Login failed",
    ):
        assert expected in messages
    dump = json.dumps(auth_log.lines)
    assert "student-password" not in dump and "student@example.com" not in dump

    user_log = capture(user_module.logger)
    with TestClient(user_module.app) as client:
        client.put("/profiles/me", json={"display_name": "Student"}, headers=auth())
    assert "Profile updated" in [line["message"] for line in user_log.lines]

    course_log = capture(course_module.logger)
    with TestClient(course_module.app) as client:
        client.post("/courses", json={"title": "Python", "description": "d"}, headers=auth("admin"))
        client.patch("/courses/1", json={"title": "Python 2"}, headers=auth("admin"))
        client.post("/courses/1/lessons", json={"title": "Intro"}, headers=auth("admin"))
    messages = [line["message"] for line in course_log.lines]
    assert {"Course created", "Course updated", "Lesson created"} <= set(messages)
