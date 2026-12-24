from datetime import date
from decimal import Decimal

import pymupdf
import pytest
from sqlalchemy.orm import Session

from app import pipeline
from app.models import Document, Fact, FactRelation, QueryTrace

A = {"X-Session-Id": "alpha"}
B = {"X-Session-Id": "beta"}


def fixture_pdf(kind="text"):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        if kind in ("image", "numbered_scan"):
            image = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), False)
            image.clear_with(100)
            page.insert_image(page.rect, pixmap=image)
            if kind == "numbered_scan":
                for number in range(1, 6):
                    page = pdf.new_page()
                    page.insert_image(page.rect, pixmap=image)
                    page.insert_text((20, 30), f"Page {number}")
        elif kind != "blank":
            page.insert_text(
                (20, 30),
                "FY"
                if kind == "short"
                else "Example annual report with financial results",
            )
        if kind == "encrypted":
            return pdf.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                owner_pw="owner",
                user_pw="reader",
            )
        return pdf.tobytes()


def upload(client, data, headers=A, name="report.pdf"):
    return client.post(
        "/documents", headers=headers, files={"file": (name, data, "application/pdf")}
    )


@pytest.mark.parametrize(
    ("kind", "status", "code"),
    [
        ("empty", 422, "empty"),
        ("blank", 422, "empty"),
        ("fake", 415, "not_pdf"),
        ("large", 413, "too_large"),
        ("broken", 422, "corrupted"),
        ("encrypted", 422, "password_protected"),
        ("image", 422, "scanned"),
        ("numbered_scan", 422, "scanned"),
        ("short", 422, "scanned"),
    ],
)
def test_rejection(client, monkeypatch, kind, status, code):
    data = {"empty": b"", "fake": b"hello", "broken": b"%PDF-1.7\nbroken"}.get(kind)
    if data is None:
        data = fixture_pdf(kind)
    if kind == "large":
        monkeypatch.setenv("MAX_UPLOAD_BYTES", str(len(data) - 1))
    response = upload(client, data)
    assert response.status_code == status, response.text
    assert response.json()["code"] == code
    assert response.json()["message"]
    if code == "scanned":
        assert response.json()["message"] == "scanned PDFs are not supported yet"
    assert not list(pipeline.upload_dir().iterdir())
    assert client.get("/documents", headers=A).json() == []


def test_corrupted_pdf_releases_temp_dir_on_rejection(tmp_path):
    bad = tmp_path / "broken.pdf"
    bad.write_bytes(b"%PDF-1.7\nbroken")
    with pytest.raises(pipeline.UploadError) as exc:
        pipeline.validate_pdf(bad)
    assert exc.value.status == 422 and exc.value.code == "corrupted"
    bad.unlink()


def test_status_stream_and_filename(client, monkeypatch):
    data = fixture_pdf()
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(len(data)))
    stages = []
    original = pipeline.pymupdf.open

    def watch(*args, **kwargs):
        with Session(client.app.state.engine) as db:
            row = db.query(Document).first()
            if row:
                stages.append((row.status, row.progress))
        return original(*args, **kwargs)

    monkeypatch.setattr(pipeline.pymupdf, "open", watch)
    response = upload(client, data, name=r"../../private\a report.pdf")
    assert response.status_code == 202, response.text
    info = response.json()
    assert info["filename"] == "a_report.pdf"
    assert info["status"] == "queued"
    assert stages == [("processing", 1)]
    key = info["document_id"]
    path = "/documents/" + key
    assert client.get(path + "/status", headers=A).json() == {
        "stage": "ready",
        "progress": 100,
        "error": None,
    }
    pdf = client.get(path + "/pdf", headers=A)
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content == data == pipeline.pdf_path(key).read_bytes()
    assert (
        client.get(path + "/pdf", headers={**A, "Range": "bytes=0-4"}).content
        == b"%PDF-"
    )
    with Session(client.app.state.engine) as db:
        assert "financial results" in db.get(Document, key).page_text[0]


def test_duplicate_and_isolation(client):
    data = fixture_pdf()
    assert upload(client, data, {}).status_code == 422
    assert client.get("/documents").status_code == 422
    key = upload(client, data).json()["document_id"]
    path = "/documents/" + key
    duplicate = upload(client, data, name="renamed.pdf")
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "duplicate"
    assert len(list(pipeline.upload_dir().iterdir())) == 1
    assert client.get("/documents", headers=B).json() == []
    for suffix in ("/status", "/pdf"):
        assert client.get(path + suffix, headers=B).status_code == 404
    assert client.delete(path, headers=B).status_code == 404
    second = upload(client, data, B)
    assert second.status_code == 202
    assert second.json()["document_id"] != key
    assert [d["document_id"] for d in client.get("/documents", headers=A).json()] == [
        key
    ]
    assert client.delete(path, headers=A).status_code == 204
    assert (
        client.get(
            "/documents/" + second.json()["document_id"] + "/pdf", headers=B
        ).content
        == data
    )


def test_failed_worker(client, monkeypatch):
    data = fixture_pdf()
    original = pipeline.pymupdf.open
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("private details")
        return original(*args, **kwargs)

    monkeypatch.setattr(pipeline.pymupdf, "open", fail_second)
    key = upload(client, data).json()["document_id"]
    state = client.get(f"/documents/{key}/status", headers=A).json()
    assert state["stage"] == "failed" and state["progress"] < 100
    assert state["error"] and "private details" not in state["error"]


def test_delete_related_records(client):
    data = fixture_pdf()
    key = upload(client, data).json()["document_id"]
    with Session(client.app.state.engine) as db:
        for fact_id in ("a", "b"):
            db.add(
                Fact(
                    fact_id=fact_id,
                    document_id=key,
                    company="Example",
                    metric_raw="Sales",
                    metric_normalized="sales",
                    value=Decimal(10),
                    raw_text="10",
                    scale=1,
                    fact_type="monetary",
                    period="FY24",
                    period_end_date=date(2024, 12, 31),
                    period_type="duration",
                    scope="group",
                    reporting_basis="GAAP",
                    pdf_page_index=0,
                    bbox=[0, 0, 1, 1],
                    extraction_method="text",
                    extraction_confidence=1,
                )
            )
        db.flush()
        db.add(FactRelation(source_id="a", target_id="b", relation="related"))
        db.add(QueryTrace(question="Direct", document_id=key, result={}))
        db.add(QueryTrace(question="Legacy", result={"operands": ["a"]}))
        db.add(QueryTrace(question="Keep", result={}))
        db.commit()
    path = "/documents/" + key
    assert client.delete(path, headers=A).status_code == 204
    assert not pipeline.pdf_path(key).exists()
    assert client.get(path + "/status", headers=A).status_code == 404
    assert client.get(path + "/pdf", headers=A).status_code == 404
    with Session(client.app.state.engine) as db:
        for model in (Document, Fact, FactRelation):
            assert db.query(model).count() == 0
        assert db.query(QueryTrace).one().question == "Keep"
    assert upload(client, data).status_code == 202


def test_openapi(client):
    spec = client.get("/openapi.json").json()
    routes = spec["paths"]
    post = routes["/documents"]["post"]
    assert "multipart/form-data" in post["requestBody"]["content"]
    assert {"202", "409", "413", "415", "422"} <= set(post["responses"])
    for path, methods in routes.items():
        if path.startswith("/documents"):
            for operation in methods.values():
                assert any(
                    param["in"] == "header"
                    and param["name"] == "X-Session-Id"
                    and param["required"]
                    for param in operation["parameters"]
                )
    assert (
        "application/pdf"
        in routes["/documents/{document_id}/pdf"]["get"]["responses"]["200"]["content"]
    )
    assert set(spec["components"]["schemas"]["Status"]["properties"]) == {
        "stage",
        "progress",
        "error",
    }
