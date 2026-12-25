from fastapi.testclient import TestClient

from app.main import create_app


def test_cors(monkeypatch):
    origin = "https://workspace.example"
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.setenv("CORS_ORIGINS", origin)
    with TestClient(create_app()) as client:
        for url in (origin, "https://other.example"):
            response = client.options(
                "/documents",
                headers={
                    "Origin": url,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "x-session-id",
                },
            )
            assert response.headers.get("access-control-allow-origin") == (
                origin if url == origin else None
            )


def test_allowed_origins_takes_precedence(monkeypatch):
    allowed = "https://primary.example"
    monkeypatch.setenv("ALLOWED_ORIGINS", allowed)
    monkeypatch.setenv("CORS_ORIGINS", "https://fallback.example")
    with TestClient(create_app()) as client:
        ok = client.options(
            "/documents",
            headers={
                "Origin": allowed,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-session-id",
            },
        )
        blocked = client.options(
            "/documents",
            headers={
                "Origin": "https://fallback.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-session-id",
            },
        )
        assert ok.headers.get("access-control-allow-origin") == allowed
        assert blocked.headers.get("access-control-allow-origin") is None
