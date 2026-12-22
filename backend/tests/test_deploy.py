import pytest
from app.main import create_app
from app.security import LIMITS
from app.config import max_upload_bytes


def test_probes(client, monkeypatch):
    assert client.get("/health/ready").json() == {"status": "ok"}

    def down():
        raise RuntimeError("sensitive detail")

    monkeypatch.setattr(client.app.state.engine, "connect", down)
    assert client.get("/health").json() == {"status": "ok"}
    response = client.get("/health/ready")
    assert response.status_code == 503 and "sensitive" not in response.text


@pytest.mark.parametrize("route", list(LIMITS))
@pytest.mark.parametrize("trust", [True, False])
def test_peer_limits(client, monkeypatch, route, trust):
    monkeypatch.setenv("TRUST_PROXY", str(trust).lower())
    monkeypatch.setitem(LIMITS, route, 1)

    def hit(peer):
        return client.post(route, headers={"X-Forwarded-For": peer})

    assert hit("192.0.2.1").status_code == 422
    limited = hit("192.0.2.3, 192.0.2.1")
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "60"
    assert limited.json()["code"] == "rate_limit"
    assert hit("192.0.2.2").status_code == (422 if trust else 429)


def test_deploy_bounds(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://example.org, *")
    with pytest.raises(ValueError):
        create_app()
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "999999999")
    assert max_upload_bytes() == 25 * 1024 * 1024
