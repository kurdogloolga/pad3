from fastapi.testclient import TestClient

from gateway.app import app


def test_gateway_openapi_describes_request_bodies_and_responses(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    with TestClient(app) as client:
        response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    paths = schema["paths"]

    register = paths["/api/auth/register"]["post"]
    assert register["requestBody"]["required"] is True
    assert register["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/RegisterRequest"
    )
    assert "security" not in register

    login = paths["/api/auth/login"]["post"]
    assert "LoginRequest" in login["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    assert "LoginResponse" in login["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]

    create_course = paths["/api/courses/courses"]["post"]
    assert create_course["security"] == [{"HTTPBearer": []}]
    assert "CourseCreate" in create_course["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    assert "CourseResponse" in create_course["responses"]["201"]["content"]["application/json"]["schema"]["$ref"]

    progress = paths["/api/progress/progress"]["put"]
    assert "ProgressUpdate" in progress["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    assert "ProgressResponse" in progress["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]

    assert "HTTPBearer" in schema["components"]["securitySchemes"]
    assert "/api/{service}/{path}" not in paths
