import pytest

from app.config import max_upload_bytes
from app.main import create_app
from app.security import LIMITS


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


def test_seed_twice(client, monkeypatch, capsys):
    import runpy
    from pathlib import Path

    import httpx
    from sqlalchemy.orm import Session

    from app.models import Document, Fact
    from app.seed import REPORT

    script = Path(__file__).resolve().parents[2] / "scripts/seed_demo.py"
    main = runpy.run_path(str(script))["main"]
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    assert main() == 1
    monkeypatch.setenv("STORAGE_BACKEND", "supabase")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "dummy-test-only")
    monkeypatch.setenv("SUPABASE_URL", "https://fake.example")
    monkeypatch.setenv("SUPABASE_BUCKET", "documents")
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    uploads = []

    def fake(_, request):
        path = request.url.path
        assert request.url.host == "fake.example"
        if path.endswith("bucket/documents"):
            return httpx.Response(200, json={"public": False})
        if request.method == "POST":
            assert "/object/documents/" in path
            uploads.append(request.read())
        else:
            assert (
                request.method == "GET" and "/object/authenticated/documents/" in path
            )
        return httpx.Response(200, content=uploads[0])

    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fake)
    headers = {"X-Session-Id": "reader"}
    assert (
        client.get("/documents/demo", headers=headers).json()["code"]
        == "demo_unavailable"
    )
    assert main() == 0
    with Session(client.app.state.engine) as db:
        ids = {f.fact_id for f in db.query(Fact)}
        assert ids
        assert main() == 0
        assert db.query(Document).count() == 1
        assert ids == {f.fact_id for f in db.query(Fact)}
    assert uploads == [REPORT.read_bytes()]
    assert "dummy-test-only" not in str(capsys.readouterr())
    assert client.get("/documents/demo").status_code == 422
    key = client.get("/documents/demo", headers=headers).json()["document_id"]
    assert client.delete("/documents/" + key, headers=headers).status_code == 404
    assert client.get(f"/documents/{key}/pdf", headers=headers).content == uploads[0]
    assert client.get("/facts/" + next(iter(ids)), headers=headers).status_code == 200
    assert client.get("/documents", headers=headers).json() == []
    body = {
        "document_id": key,
        "question": "What was Apple's operating margin for FY2026?",
    }
    for reader, hit in [("one", False), ("one", True), ("two", False)]:
        answer = client.post("/ask", headers={"X-Session-Id": reader}, json=body).json()
        assert answer["cache_hit"] is hit
        assert answer["status"] == "verified" and "33.01%" in answer["answer"]


def test_smoke_deletes_even_on_bad_readback(monkeypatch, capsys):
    import httpx

    from scripts.smoke_deployed import smoke

    deleted = False

    def respond(request):
        nonlocal deleted
        path = request.url.path
        if path == "/documents":
            return httpx.Response(202, json={"document_id": "temp"})
        if request.method == "DELETE":
            deleted = True
            return httpx.Response(204)
        if deleted:
            return httpx.Response(404)
        if path.endswith("/status"):
            return httpx.Response(200, json={"stage": "ready"})
        return httpx.Response(200, text="unexpected sensitive response")

    monkeypatch.setattr(
        httpx, "get", lambda *a, **kw: httpx.Response(200, text="FinProof")
    )
    with httpx.Client(
        base_url="https://fake.example", transport=httpx.MockTransport(respond)
    ) as api:
        assert smoke(api, "https://frontend.example") == 1
    output = capsys.readouterr().out
    assert deleted and "FAIL Read back" in output and "PASS Confirm removal" in output
    assert "sensitive" not in output
