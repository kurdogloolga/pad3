import sqlite3

from fastapi.testclient import TestClient

import services.users.app as user_service
from shared.security import create_token


def test_database_errors_return_generic_service_unavailable(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("JWT_SECRET", "database-error-test-secret")
    token = create_token("student-1", "student")

    with TestClient(user_service.app) as client:
        def fail_to_connect():
            raise sqlite3.OperationalError("sensitive database path")

        monkeypatch.setattr(user_service, "connect", fail_to_connect)
        response = client.get(
            "/profiles/me",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Request-ID": "database-error-request",
            },
        )

    assert response.status_code == 503
    assert response.json() == {"detail": "Database temporarily unavailable"}
    assert "sensitive database path" not in response.text
    assert response.headers["X-Request-ID"] == "database-error-request"
