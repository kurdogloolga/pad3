from fastapi.testclient import TestClient

from services.auth.app import app
from services.courses.app import app as course_app
from shared.security import create_token


def test_registration_login_and_me(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-password")

    with TestClient(app) as client:
        registered = client.post(
            "/register",
            json={"email": "student@example.com", "password": "student-password"},
        )
        assert registered.status_code == 201
        assert registered.json()["role"] == "student"
        assert client.post(
            "/register",
            json={"email": "student@example.com", "password": "student-password"},
        ).status_code == 409

        login = client.post(
            "/login",
            json={"email": "student@example.com", "password": "student-password"},
        )
        assert login.status_code == 200
        profile = client.get(
            "/me",
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )
        assert profile.status_code == 200
        assert profile.json() == {"id": registered.json()["id"], "role": "student"}


def test_admin_account_can_create_course(monkeypatch, tmp_path):
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "courses.db"))
    admin_token = create_token("admin-1", "admin")
    student_token = create_token("student-1", "student")

    with TestClient(course_app) as client:
        forbidden = client.post(
            "/courses",
            json={"title": "Python basics", "description": "First steps."},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert forbidden.status_code == 403

        created = client.post(
            "/courses",
            json={"title": "Python basics", "description": "First steps."},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert created.status_code == 201
        assert created.json()["title"] == "Python basics"
