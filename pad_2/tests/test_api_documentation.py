"""API documentation must be complete and must match the real endpoints."""

import re
from pathlib import Path

import pytest

import services.auth.app as auth_module
import services.courses.app as course_module
import services.enrollments.app as enrollment_module
import services.notifications.app as notification_module
import services.progress.app as progress_module
import services.users.app as user_module
from gateway.app import app as gateway_app

README = Path(__file__).resolve().parents[1] / "README.md"
APPS = {
    "gateway": gateway_app,
    "auth": auth_module.app,
    "users": user_module.app,
    "courses": course_module.app,
    "enrollments": enrollment_module.app,
    "progress": progress_module.app,
    "notifications": notification_module.app,
}


def operations(app):
    for path, methods in app.openapi()["paths"].items():
        for method, operation in methods.items():
            yield method.upper(), path, operation


def test_readme_lists_exactly_the_gateway_endpoints():
    rows = re.findall(r"^\| ((?:`[A-Z]+`(?:, )?)+) \| `(/[^`]*)`", README.read_text(encoding="utf-8"), re.M)
    documented = {(method, path) for methods, path in rows for method in re.findall(r"`([A-Z]+)`", methods)}
    assert documented == {(method, path) for method, path, _ in operations(gateway_app)}


@pytest.mark.parametrize("name", APPS)
def test_every_operation_has_summary_tag_and_response_schema(name):
    for method, path, operation in operations(APPS[name]):
        success = next(code for code in operation["responses"] if code.startswith("2"))
        schema = operation["responses"][success]["content"]["application/json"]["schema"]
        assert schema, f"{name}: {method} {path} has no response schema"
        assert operation.get("summary") and operation.get("tags"), f"{name}: {method} {path}"
        assert operation["responses"].get("422", {}).get("description") != "Validation Error", f"{name}: {method} {path}"


@pytest.mark.parametrize("name", APPS)
def test_protected_operations_declare_security_and_401(name):
    for method, path, operation in operations(APPS[name]):
        if "security" in operation:
            assert "401" in operation["responses"], f"{name}: {method} {path}"


def test_gateway_and_services_document_the_same_operations():
    internal = {("GET", "/enrollments/courses/{course_id}/mine")}
    expected = {
        (method, f"/api/{name}{path}")
        for name, app in APPS.items()
        if name != "gateway"
        for method, path, _ in operations(app)
        if path not in ("/health", "/ready") and (method, path) not in internal
    }
    own = {("GET", "/health"), ("GET", "/ready"), ("GET", "/api/dashboard")}
    assert {(method, path) for method, path, _ in operations(gateway_app)} - own == expected


def test_error_codes_are_specific_to_the_endpoint():
    documented = {(method, path): set(op["responses"]) for method, path, op in operations(gateway_app)}
    assert "409" not in documented["GET", "/api/users/profiles/me"]
    assert "403" not in documented["GET", "/api/courses/courses"]
    assert {"400", "403", "404", "422"} <= documented["PATCH", "/api/courses/courses/{course_id}"]
    assert {"404", "409", "422"} <= documented["POST", "/api/enrollments/enrollments"]


def test_validation_error_is_documented_as_a_list():
    schemas = gateway_app.openapi()["components"]["schemas"]
    assert schemas["ValidationErrorResponse"]["properties"]["detail"]["type"] == "array"
    responses = gateway_app.openapi()["paths"]["/api/courses/courses"]["post"]["responses"]
    assert responses["422"]["content"]["application/json"]["schema"]["$ref"].endswith("/ValidationErrorResponse")
