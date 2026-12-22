import json
from uuid import uuid4

import httpx
import pytest

from app.config import upload_dir
from app.seed import REPORT
from app.storage import StorageError, storage_backend


def configure(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://project.example")
    monkeypatch.setenv("SUPABASE_BUCKET", "reports")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "mock-only")


def test_private_storage_lifecycle(client, monkeypatch):
    configure(monkeypatch)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    data = REPORT.read_bytes()
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(len(data)))
    objects = {}
    calls = []
    public = False
    fail_delete = False

    def request(_, req):
        assert req.url.host == "project.example" and not req.url.query
        assert req.headers["apikey"] == "mock-only"
        assert req.headers["authorization"] == "Bearer mock-only"
        assert "x-session-id" not in req.headers
        path = req.url.path.removeprefix("/storage/v1/")
        calls.append((req.method, path))
        if path == "bucket/reports":
            return httpx.Response(200, json={"public": public})
        if req.method == "POST":
            assert path.startswith("object/reports/")
            assert req.headers["x-upsert"] == "false"
            objects[path.split("/")[-1]] = req.read()
            return httpx.Response(200, json={})
        if req.method == "DELETE":
            assert path == "object/reports"
            if fail_delete:
                return httpx.Response(500, text="provider internals")
            for key in json.loads(req.read())["prefixes"]:
                del objects[key]
            return httpx.Response(200, json=[])
        assert req.method == "GET" and path.startswith("object/authenticated/reports/")
        return httpx.Response(200, content=objects[path.split("/")[-1]])

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", request)
    owner = {"X-Session-Id": "owner"}

    def submit():
        return client.post(
            "/documents",
            headers=owner,
            files={"file": ("../../evil.pdf", data)},
            data={"company": "Apple Inc."},
        )

    doc = submit().json()["document_id"]
    route = "/documents/" + doc
    assert objects == {doc + ".pdf": data}
    assert not list(upload_dir().iterdir())
    assert client.get(route + "/status", headers=owner).json()["stage"] == "ready"
    count = len(calls)
    assert submit().status_code == 409
    assert client.get(route + "/pdf").status_code == 422
    other = {"X-Session-Id": "other"}
    assert client.get(route + "/pdf", headers=other).status_code == 404
    assert client.delete(route, headers=other).status_code == 404
    assert len(calls) == count
    pdf = client.get(route + "/pdf", headers=owner)
    assert pdf.content == data and "location" not in pdf.headers
    assert pdf.headers["cache-control"] == "private, no-store"
    partial = client.get(route + "/pdf", headers={**owner, "Range": "bytes=0-4"})
    assert partial.status_code == 206 and partial.content == b"%PDF-"

    def ask():
        return client.post(
            "/ask",
            headers=owner,
            json={"document_id": doc, "question": "What was revenue in FY2026?"},
        ).json()

    assert ask()["status"] == "verified"
    public = True
    assert client.get(route + "/pdf", headers=owner).status_code == 503
    assert ask()["status"] == "insufficient_evidence"
    public = False
    fail_delete = True
    failed = client.delete(route, headers=owner)
    assert failed.status_code == 503 and "provider internals" not in failed.text
    assert client.get(route + "/status", headers=owner).status_code == 200
    fail_delete = False
    assert client.delete(route, headers=owner).status_code == 204
    assert not objects
    assert client.get(route + "/pdf", headers=owner).status_code == 404


def test_invalid_config_and_object_names(monkeypatch):
    with pytest.raises(StorageError):
        storage_backend().delete("../other")
    configure(monkeypatch)
    monkeypatch.setenv("SUPABASE_URL", "http://project.example")
    with pytest.raises(ValueError):
        storage_backend()
    monkeypatch.setenv("STORAGE_BACKEND", "unknown")
    with pytest.raises(ValueError):
        storage_backend()


def test_local_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    storage = storage_backend()
    doc = str(uuid4())
    storage.put(doc, REPORT)
    with pytest.raises(FileExistsError):
        storage.put(doc, REPORT)
    with storage.materialize(doc) as path:
        assert path.read_bytes() == REPORT.read_bytes()
