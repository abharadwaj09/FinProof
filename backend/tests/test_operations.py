from time import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import jobs
from app.main import create_app
from app.models import Document
from app.seed import REPORT


def test_worker_restart_and_lock(client, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "26214400")
    monkeypatch.setenv("DURABLE_PROCESSING", "true")
    headers = {"X-Session-Id": "worker"}
    doc = client.post(
        "/documents",
        headers=headers,
        files={"file": ("statement.pdf", REPORT.read_bytes())},
    ).json()
    engine = client.app.state.engine
    assert doc["status"] == "queued"
    with Session(engine) as session:
        row = session.get(Document, doc["document_id"])
        assert row.status == "queued"
        row.status = "extracting"
        session.commit()
    with jobs.claim(engine) as locked:
        assert locked and not jobs.work_once(engine)
    assert jobs.work_once(engine)
    assert not jobs.work_once(engine)
    assert client.get("/documents", headers=headers).json()[0]["has_facts"]


def test_account_binding(client, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "26214400")
    monkeypatch.setenv("OIDC_ISSUER", "https://identity.example")
    monkeypatch.setenv("OIDC_AUDIENCE", "finproof")
    with pytest.raises(ValueError):
        create_app()
    monkeypatch.setenv("OIDC_JWKS_URL", "https://identity.example/keys")
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda *_: SimpleNamespace(key=private.public_key()),
    )

    def auth(sub, aud="finproof", ttl=60):
        now = int(time())
        token = jwt.encode(
            {
                "iss": "https://identity.example",
                "sub": sub,
                "aud": aud,
                "iat": now,
                "exp": now + ttl,
            },
            private,
            algorithm="RS256",
        )
        return {"Authorization": "Bearer " + token, "X-Session-Id": "same"}

    with TestClient(create_app()) as account:
        assert account.get("/health").status_code == 200
        for headers in ({}, auth("a", "unrelated"), auth("a", ttl=-1)):
            assert account.get("/documents", headers=headers).status_code == 401
        assert (
            account.post(
                "/documents",
                headers=auth("a"),
                files={"file": ("report.pdf", REPORT.read_bytes())},
            ).status_code
            == 202
        )
        assert account.get("/documents", headers=auth("b")).json() == []
        doc = account.get("/documents", headers=auth("a")).json()[0]["document_id"]
        answer = account.post(
            "/ask",
            headers=auth("a"),
            json={"document_id": doc, "question": "Revenue FY2026"},
        ).json()
        path = f"/documents/{doc}/history"
        assert account.get(path, headers=auth("b")).status_code == 404
    with TestClient(create_app()) as account:
        assert len(account.get("/documents", headers=auth("a")).json()) == 1
        assert (
            account.get(path, headers=auth("a")).json()[0]["answer"] == answer["answer"]
        )
        assert account.delete("/documents/" + doc, headers=auth("a")).status_code == 204
        assert account.get(path, headers=auth("a")).status_code == 404
    assert (
        client.get("/documents", headers={"X-Session-Id": "acct_reserved"}).status_code
        == 401
    )


def test_redis_counters_shared_across_apps_and_fail_closed(monkeypatch, client):
    from app import security

    counts = {}

    class Counter:
        def pipeline(self, transaction):
            assert transaction
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def incr(self, key):
            self.key = key
            return self

        def expire(self, key, timeout, nx):
            assert nx and timeout == 60 and key == self.key
            return self

        async def execute(self):
            counts[self.key] = counts.get(self.key, 0) + 1
            return counts[self.key], True

    monkeypatch.setattr(security.Redis, "from_url", lambda *args, **kw: Counter())
    monkeypatch.setenv("REDIS_URL", "redis://localhost")
    monkeypatch.setitem(security.LIMITS, "/ask", 1)
    with TestClient(create_app()) as first, TestClient(create_app()) as second:
        assert first.post("/ask").status_code == 422
        assert second.post("/ask").status_code == 429

        def down(*args, **kwargs):
            raise OSError("sensitive details")

        monkeypatch.setattr(Counter, "pipeline", down)
        res = second.post("/ask")
        assert res.status_code == 503 and "sensitive" not in res.text
