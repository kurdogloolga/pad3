import json
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import services.auth.app as auth_service
import services.courses.app as course_service
import services.enrollments.app as enrollment_service
import gateway.app as gateway_service
import services.notifications.app as notification_service
import services.progress.app as progress_service
import services.users.app as user_service
from fastapi.testclient import TestClient
from shared.database import connect as database_connect


class LocalServiceClient:
    def __init__(self, *, clients: dict[str, TestClient], **_):
        self.clients = clients

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get(self, url, **kwargs):
        return await self.request("GET", url, **kwargs)

    async def request(self, method, url, params=None, content=None, headers=None):
        parsed = urlsplit(url)
        return self.clients[parsed.hostname].request(
            method,
            parsed.path,
            params=params,
            content=content,
            headers=headers,
        )


def test_student_course_enrollment_progress_notification_flow(monkeypatch, tmp_path):
    monkeypatch.setenv("JWT_SECRET", "integration-test-secret-long-enough")
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("RABBITMQ_HOST", raising=False)
    monkeypatch.setattr(enrollment_service, "_publish_outbox", lambda: None)

    service_apps = {
        "auth-service": auth_service.app,
        "user-service": user_service.app,
        "course-service": course_service.app,
        "enrollment-service": enrollment_service.app,
        "progress-service": progress_service.app,
        "notification-service": notification_service.app,
    }
    database_paths = {
        service: tmp_path / f"{service}.db" for service in service_apps
    }

    @contextmanager
    def connect_to(path: Path):
        previous = os.environ.get("DB_PATH")
        os.environ["DB_PATH"] = str(path)
        try:
            with database_connect() as connection:
                yield connection
        finally:
            if previous is None:
                os.environ.pop("DB_PATH", None)
            else:
                os.environ["DB_PATH"] = previous

    with ExitStack() as stack:
        clients = {}
        for service_name, service_app in service_apps.items():
            path = database_paths[service_name]
            monkeypatch.setenv("DB_PATH", str(path))
            clients[service_name] = stack.enter_context(TestClient(service_app))
            monkeypatch.setattr(
                service_app_module(service_name),
                "connect",
                lambda path=path: connect_to(path),
            )

        for environment_name, service_host in {
            "AUTH_SERVICE_URL": "auth-service",
            "USER_SERVICE_URL": "user-service",
            "COURSE_SERVICE_URL": "course-service",
            "ENROLLMENT_SERVICE_URL": "enrollment-service",
            "PROGRESS_SERVICE_URL": "progress-service",
            "NOTIFICATION_SERVICE_URL": "notification-service",
        }.items():
            monkeypatch.setenv(environment_name, f"http://{service_host}:8000")
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **kwargs: LocalServiceClient(clients=clients, **kwargs),
        )

        gateway = stack.enter_context(TestClient(gateway_service.app))

        registration = gateway.post(
            "/api/auth/register",
            json={"email": "student@example.com", "password": "student-password"},
        )
        assert registration.status_code == 201
        student_token = gateway.post(
            "/api/auth/login",
            json={"email": "student@example.com", "password": "student-password"},
        ).json()["access_token"]

        admin_login = gateway.post(
            "/api/auth/login",
            json={"email": "admin@learn-platform.com", "password": "ChangeMe123!"},
        )
        assert admin_login.status_code == 200
        admin_token = admin_login.json()["access_token"]

        profile = gateway.put(
            "/api/users/profiles/me",
            json={"display_name": "Student", "bio": "Learning Python"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert profile.status_code == 200

        created_course = gateway.post(
            "/api/courses/courses",
            json={"title": "Python basics", "description": "First steps."},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert created_course.status_code == 201
        course_id = created_course.json()["id"]

        enrollment = gateway.post(
            "/api/enrollments/enrollments",
            json={"course_id": course_id},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert enrollment.status_code == 201
        assert gateway.post(
            "/api/enrollments/enrollments",
            json={"course_id": course_id},
            headers={"Authorization": f"Bearer {student_token}"},
        ).status_code == 409

        lesson = gateway.post(
            f"/api/courses/courses/{course_id}/lessons",
            json={"title": "Variables", "content": "x = 1"},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert lesson.status_code == 201
        lesson_id = str(lesson.json()["id"])

        missing_lesson = gateway.put(
            "/api/progress/progress",
            json={"course_id": course_id, "lesson_id": "999", "completed": True},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert missing_lesson.status_code == 404

        progress = gateway.put(
            "/api/progress/progress",
            json={"course_id": course_id, "lesson_id": lesson_id, "completed": True},
            headers={"Authorization": f"Bearer {student_token}", "X-Request-ID": "trace-progress-1"},
        )
        assert progress.status_code == 200
        assert progress.headers["X-Request-ID"] == "trace-progress-1"
        assert progress.json()["completed"] is True

        with connect_to(database_paths["enrollment-service"]) as connection:
            event_payload = connection.execute("SELECT payload FROM outbox").fetchone()["payload"]
        event = json.loads(event_payload)
        published_events = []

        def deliver_event(message):
            published_events.append(message)
            notification_service._save_event(message)

        monkeypatch.setattr(enrollment_service, "publish_event", deliver_event)
        enrollment_service.publish_pending_events()
        notification_service._save_event(event)
        assert published_events == [event]

        with connect_to(database_paths["enrollment-service"]) as connection:
            assert connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0

        notifications = gateway.get(
            "/api/notifications/notifications/me",
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert notifications.status_code == 200
        assert len(notifications.json()) == 1
        assert "Python basics" in notifications.json()[0]["message"]
        assert notifications.headers.get("X-Request-ID")


def service_app_module(service_name: str):
    return {
        "auth-service": auth_service,
        "user-service": user_service,
        "course-service": course_service,
        "enrollment-service": enrollment_service,
        "progress-service": progress_service,
        "notification-service": notification_service,
    }[service_name]
