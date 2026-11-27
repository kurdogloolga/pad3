import json
import logging
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

import gateway.app as gateway_module
import services.auth.app as auth_module
import services.courses.app as course_module
import services.enrollments.app as enrollment_module
import services.notifications.app as notification_module
import services.progress.app as progress_module
import services.users.app as user_module
from shared.observability import JsonFormatter
from shared.security import create_token

REQUIRED_FIELDS = {"timestamp", "service", "level", "request_id", "message"}


class CaptureHandler(logging.Handler):
    def __init__(self, service: str):
        super().__init__()
        self.setFormatter(JsonFormatter(service))
        self.lines: list[dict] = []

    def emit(self, record):
        self.lines.append(json.loads(self.format(record)))


def capture(logger: logging.Logger, service: str) -> CaptureHandler:
    handler = CaptureHandler(service)
    logger.addHandler(handler)
    return handler


def test_request_and_business_logs_are_structured_and_share_request_id(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "enrollments.db"))
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.setattr(enrollment_module, "_publish_outbox", lambda: None)
    forwarded = {}

    class CourseClient:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def get(self, url, headers):
            forwarded.update(headers)
            return httpx.Response(200, json={"title": "Python basics"})

    monkeypatch.setattr(enrollment_module.httpx, "AsyncClient", CourseClient)
    handler = capture(enrollment_module.logger, "enrollment-service")
    try:
        with TestClient(enrollment_module.app) as client:
            response = client.post(
                "/enrollments",
                json={"course_id": 3},
                headers={
                    "Authorization": f"Bearer {create_token('student-1', 'student')}",
                    "X-Request-ID": "trace-123",
                },
            )
    finally:
        enrollment_module.logger.removeHandler(handler)

    assert response.status_code == 201
    assert forwarded["X-Request-ID"] == "trace-123"
    assert handler.lines, "service produced no logs"
    for line in handler.lines:
        assert REQUIRED_FIELDS <= line.keys()
        assert line["service"] == "enrollment-service"
        assert line["request_id"] == "trace-123"
    messages = [line["message"] for line in handler.lines]
    assert "Enrollment created" in messages
    assert "POST /enrollments 201" in messages


def test_background_consumer_logs_carry_request_id_from_event(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "notifications.db"))
    notification_module.initialize(notification_module.SCHEMA)
    handler = capture(notification_module.logger, "notification-service")
    event = {
        "event_id": "event-1",
        "event_type": "enrollment.created",
        "user_id": "student-1",
        "course_id": 1,
        "course_title": "Python basics",
        "request_id": "trace-456",
    }
    try:
        notification_module._save_event(event)
        notification_module._save_event(event)
    finally:
        notification_module.logger.removeHandler(handler)

    assert [line["message"] for line in handler.lines] == ["Notification stored", "Duplicate event ignored"]
    assert all(REQUIRED_FIELDS <= line.keys() for line in handler.lines)
    assert all(line["request_id"] == "trace-456" for line in handler.lines)


def test_exceptions_are_logged_as_json_with_traceback_only_in_logs():
    record = logging.LogRecord("svc", logging.ERROR, __file__, 1, "Delivery failed", None, None)
    try:
        raise RuntimeError("broker down")
    except RuntimeError:
        import sys

        record.exc_info = sys.exc_info()
    line = json.loads(JsonFormatter("enrollment-service").format(record))
    assert REQUIRED_FIELDS <= line.keys()
    assert line["level"] == "ERROR"
    assert line["error_type"] == "RuntimeError"
    assert "broker down" in line["exception"]


class TimeoutClient:
    def __init__(self, **_):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get(self, url, headers):
        raise httpx.ReadTimeout("timed out")


class UnavailableClient(TimeoutClient):
    async def get(self, url, headers):
        raise httpx.ConnectError("connection refused")


def test_dependent_service_timeout_returns_504_and_outage_returns_502(monkeypatch, tmp_path):
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.setattr(enrollment_module, "_publish_outbox", lambda: None)
    headers = {"Authorization": f"Bearer {create_token('student-1', 'student')}"}

    monkeypatch.setenv("DB_PATH", str(tmp_path / "enrollments.db"))
    with TestClient(enrollment_module.app) as client:
        monkeypatch.setattr(enrollment_module.httpx, "AsyncClient", TimeoutClient)
        timed_out = client.post("/enrollments", json={"course_id": 1}, headers=headers)
        monkeypatch.setattr(enrollment_module.httpx, "AsyncClient", UnavailableClient)
        unavailable = client.post("/enrollments", json={"course_id": 1}, headers=headers)
    assert timed_out.status_code == 504
    assert timed_out.json() == {"detail": "Course service timed out"}
    assert unavailable.status_code == 502

    monkeypatch.setenv("DB_PATH", str(tmp_path / "progress.db"))
    with TestClient(progress_module.app) as client:
        monkeypatch.setattr(progress_module.httpx, "AsyncClient", TimeoutClient)
        progress = client.put(
            "/progress", json={"course_id": 1, "lesson_id": "1", "completed": True}, headers=headers
        )
    assert progress.status_code == 504
    assert "Traceback" not in progress.text


@pytest.mark.parametrize("value", ["A" * 129, 'x","level":"FAKE', "a b", ""])
def test_unsafe_request_id_is_replaced(monkeypatch, tmp_path, value):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "progress.db"))
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    with TestClient(progress_module.app) as client:
        replaced = client.get("/health", headers={"X-Request-ID": value}).headers["X-Request-ID"]
        assert str(uuid.UUID(replaced)) == replaced
        assert client.get("/health", headers={"X-Request-ID": "trace-1"}).headers["X-Request-ID"] == "trace-1"


def test_every_service_logs_requests_with_required_fields(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "service.db"))
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.delenv("RABBITMQ_HOST", raising=False)
    monkeypatch.setattr(enrollment_module, "_publish_outbox", lambda: None)
    apps = {
        "api-gateway": gateway_module,
        "auth-service": auth_module,
        "user-service": user_module,
        "course-service": course_module,
        "enrollment-service": enrollment_module,
        "progress-service": progress_module,
        "notification-service": notification_module,
    }
    for service, module in apps.items():
        handler = capture(module.logger, service)
        try:
            with TestClient(module.app) as client:
                client.get("/health", headers={"X-Request-ID": "trace-all"})
        finally:
            module.logger.removeHandler(handler)
        line = next(item for item in handler.lines if item["message"] == "GET /health 200")
        assert REQUIRED_FIELDS <= line.keys()
        assert (line["service"], line["request_id"], line["level"]) == (service, "trace-all", "INFO")
