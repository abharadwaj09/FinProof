from fastapi.testclient import TestClient

from app.main import create_app


def test_cors(monkeypatch):
    origin = "https://workspace.example"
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
