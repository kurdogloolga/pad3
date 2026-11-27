from fastapi.testclient import TestClient

from services.courses.app import app
from shared.security import create_token


def test_lessons_are_ordered_admin_only_and_counted(monkeypatch, tmp_path):
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "courses.db"))
    admin = {"Authorization": f"Bearer {create_token('admin-1', 'admin')}"}
    student = {"Authorization": f"Bearer {create_token('student-1', 'student')}"}

    with TestClient(app) as client:
        course = client.post(
            "/courses", json={"title": "Python basics", "description": "First steps."}, headers=admin
        ).json()
        assert course["lesson_count"] == 0

        assert client.post(
            f"/courses/{course['id']}/lessons", json={"title": "Intro"}, headers=student
        ).status_code == 403
        assert client.post("/courses/999/lessons", json={"title": "Intro"}, headers=admin).status_code == 404
        assert client.post(f"/courses/{course['id']}/lessons", json={"title": ""}, headers=admin).status_code == 422

        first = client.post(
            f"/courses/{course['id']}/lessons", json={"title": "Intro", "content": "Hello"}, headers=admin
        )
        second = client.post(f"/courses/{course['id']}/lessons", json={"title": "Variables"}, headers=admin)
        assert first.status_code == second.status_code == 201
        assert [first.json()["position"], second.json()["position"]] == [1, 2]

        lessons = client.get(f"/courses/{course['id']}/lessons", headers=student)
        assert [lesson["title"] for lesson in lessons.json()] == ["Intro", "Variables"]
        assert client.get("/courses/999/lessons", headers=student).status_code == 404

        assert client.get(f"/courses/{course['id']}", headers=student).json()["lesson_count"] == 2
        assert client.get("/courses", headers=student).json()[0]["lesson_count"] == 2
