from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def test_frontend_files_are_complete_and_self_contained():
    html = (FRONTEND / "public" / "index.html").read_text(encoding="utf-8")
    script = (FRONTEND / "public" / "app.js").read_text(encoding="utf-8")

    assert 'src="app.js"' in html and 'href="styles.css"' in html
    assert "http://" not in html and "https://" not in html
    assert "innerHTML" not in script
    assert "localStorage" not in script
    assert script.count("{") == script.count("}")
    assert script.count("(") == script.count(")")
    for endpoint in (
        "/auth/login",
        "/auth/register",
        "/courses/courses",
        "/enrollments/enrollments",
        "/progress/progress",
        "/notifications/notifications/me",
        "/users/profiles/me",
    ):
        assert endpoint in script


def test_nginx_proxies_api_to_gateway_with_security_headers():
    config = (FRONTEND / "nginx.conf").read_text(encoding="utf-8")

    assert "location /api/" in config
    assert "http://gateway:8000" in config
    assert "Content-Security-Policy" in config
    assert "X-Request-ID" in config
    assert "location = /healthz" in config
