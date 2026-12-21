
import pymupdf
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Fact
from app.seed import REPORT

OWNER = {"X-Session-Id": "statements"}
OTHER = {"X-Session-Id": "someone-else"}


@pytest.fixture
def apple(client, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    result = client.post(
        "/documents",
        headers=OWNER,
        files={"file": ("apple.pdf", REPORT.read_bytes(), "application/pdf")},
    )
    assert result.status_code == 202
    return result.json()["document_id"]


def test_batch_isolation_limits_and_page_reuse(client, apple, monkeypatch):
    with Session(client.app.state.engine) as db:
        ids = {
            (f.metric_normalized, f.period): f.fact_id
            for f in db.scalars(
                select(Fact).filter_by(document_id=apple, statement="income")
            )
        }
    sales = ids["revenue", "FY2026"]
    income = ids["operating_income", "FY2026"]
    prior = ids["revenue", "FY2025"]
    margin = f"margin({income},{sales})"
    growth = f"percent_change({sales},{prior})"

    def batch(programs, headers=OWNER):
        return client.post(
            "/calculate/batch",
            headers=headers,
            json={"document_id": apple, "programs": programs},
        )

    assert batch([margin], OTHER).status_code == 404
    assert batch([]).status_code == 422
    assert batch([margin] * 101).status_code == 422
    expected = client.post(
        "/calculate", headers=OWNER, json={"document_id": apple, "program": margin}
    ).json()
    calls = []
    original = pymupdf.Document.load_page

    def count(pdf, index):
        calls.append(index)
        return original(pdf, index)

    monkeypatch.setattr(pymupdf.Document, "load_page", count)
    monkeypatch.setenv("CALCULATION_MAX_DEPTH", "1")
    results = batch(
        [margin, growth, "add(F1,F2)", "bad()", f"divide({margin},{sales})", margin]
    ).json()
    assert calls == [34]
    assert results[0] == results[-1] == expected
    assert results[1]["answer"].startswith("15.06%")
    assert [x["error"]["code"] for x in results[2:5]] == [
        "unknown_fact",
        "unknown_operation",
        "depth_limit",
    ]
    assert all(len(x["checks"]) == 7 for x in results[:2])
    with Session(client.app.state.engine) as db:
        db.get(Fact, income).raw_text = "tampered"
        db.commit()
    first, second = batch([margin, growth]).json()
    assert not first["checks"][1]["passed"] and first["result"] is None
    assert second["status"] == "verified"
