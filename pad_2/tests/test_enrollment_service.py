import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

import services.enrollments.app as enrollment_module
from shared.security import create_token


class CourseClient:
    def __init__(self, timeout: float):
        self.timeout = timeout

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get(self, url: str, headers: dict[str, str]):
        assert url.endswith("/courses/7")
        assert headers["Authorization"].startswith("Bearer ")
        return httpx.Response(200, json={"title": "Python basics"})


def test_enrollment_validates_course_and_records_outbox(monkeypatch, tmp_path):
    database_path = tmp_path / "enrollments.db"
    monkeypatch.setenv("DB_PATH", str(database_path))
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.setattr(enrollment_module, "_publish_outbox", lambda: None)
    monkeypatch.setattr(enrollment_module.httpx, "AsyncClient", CourseClient)
    token = create_token("student-1", "student")

    with TestClient(enrollment_module.app) as client:
        response = client.post(
            "/enrollments",
            json={"course_id": 7},
            headers={"Authorization": f"Bearer {token}"},
        )
        duplicate = client.post(
            "/enrollments",
            json={"course_id": 7},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 201
    assert response.json()["course_id"] == 7
    assert duplicate.status_code == 409

    with sqlite3.connect(database_path) as connection:
        outbox = connection.execute("SELECT payload FROM outbox").fetchone()
    assert outbox is not None
    assert '"event_type": "enrollment.created"' in outbox[0]
    assert '"course_title": "Python basics"' in outbox[0]

    def fail_publish(_):
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr(enrollment_module, "publish_event", fail_publish)
    with pytest.raises(RuntimeError, match="broker unavailable"):
        enrollment_module.publish_pending_events()
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1

    monkeypatch.setattr(enrollment_module, "publish_event", lambda _: None)
    enrollment_module.publish_pending_events()
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0
