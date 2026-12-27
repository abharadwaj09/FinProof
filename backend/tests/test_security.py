import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.security import LIMITS, Guard


@pytest.mark.parametrize(
    ("path", "limit"),
    [
        ("/calculate", 60),
        ("/calculate/batch", 12),
    ],
)
def test_calculation_routes_have_independent_rate_limits(monkeypatch, path, limit):
    monkeypatch.delenv("REDIS_URL", raising=False)
    app = FastAPI()
    app.add_middleware(Guard)

    @app.post(path)
    def calculate():
        return {"status": "ok"}

    with TestClient(app) as client:
        for _ in range(limit):
            response = client.post(path)
            assert response.status_code == 200

        blocked = client.post(path)
        assert blocked.status_code == 429
        assert blocked.json()["code"] == "rate_limit"
        assert blocked.headers["retry-after"] == "60"


def test_calculation_route_limits_do_not_share_buckets(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    app = FastAPI()
    app.add_middleware(Guard)

    @app.post("/calculate")
    def calculate():
        return {"status": "ok"}

    @app.post("/calculate/batch")
    def batch():
        return {"status": "ok"}

    with TestClient(app) as client:
        for _ in range(LIMITS["/calculate/batch"]):
            assert client.post("/calculate/batch").status_code == 200

        # Exhausting the batch budget must not consume the single-calculate budget.
        assert client.post("/calculate").status_code == 200
