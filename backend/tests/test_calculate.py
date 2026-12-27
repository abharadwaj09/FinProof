from dataclasses import replace
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import calculate as calculate_module
from app.calculation_engine import evaluator
from app.calculation_python import PythonExecution
from app.models import Fact
from app.pipeline import pdf_path
from app.seed import REPORT


def test_calculate_apple(client, monkeypatch):
    headers = {"X-Session-Id": "reviewer"}
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    upload = client.post(
        "/documents",
        headers=headers,
        files={"file": ("apple.pdf", REPORT.read_bytes(), "application/pdf")},
        data={"company": "Apple Inc."},
    )
    assert upload.status_code == 202
    doc = upload.json()["document_id"]
    with Session(client.app.state.engine) as db:
        keys = {
            (f.metric_normalized, f.period): f.fact_id
            for f in db.scalars(
                select(Fact).filter_by(document_id=doc, statement="income")
            )
        }
    a, b, c = (keys["revenue", year] for year in ("FY2026", "FY2025", "FY2024"))
    d = keys["operating_income", "FY2026"]

    def post(program, session=headers):
        return client.post(
            "/calculate", headers=session, json={"document_id": doc, "program": program}
        )

    schema = client.get("/openapi.json").json()
    assert "/calculate" in schema["paths"]
    margin = f"margin({d},{a})"
    assert post(margin, {}).status_code == 422
    assert post(margin, {"X-Session-Id": "other"}).status_code == 404
    assert post("__import__(os)").status_code == 422
    missing = post(f"add({a},unknown)").json()
    assert missing["error"]["code"] == "unknown_fact"
    assert missing["result"] is None
    assert missing["status"] == "insufficient_evidence"
    with monkeypatch.context() as patch:
        patch.setenv("CALCULATION_MAX_DEPTH", "1")
        assert post(f"divide(subtract({a},{b}),{b})").json()["code"] == "depth_limit"
    zero = post(f"divide({a},subtract({a},{a}))").json()
    assert zero["error"]["code"] == "division_by_zero" and zero["result"] is None
    for program, answer in [
        (margin, "33.01%"),
        (f"percent_change({a},{b})", "15.06%"),
        (f"cagr({c},{a})", "10.66%"),
    ]:
        response = post(program)
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "verified"
        assert data["formula"] == program and data["answer"] == answer + " (percentage)"
        assert data["result"]["representation"] == "percentage"
        assert (
            data["result"]["unit"] == "%" and data["result"]["result_type"] == "percent"
        )
        assert len(data["checks"]) == 8 and all(
            check["passed"] for check in data["checks"]
        )
        assert data["python_replay_status"] == "matched"
        assert data["python_code"].startswith("from decimal import ")
        assert Decimal(data["python_output"].strip()) == Decimal(
            data["result"]["value"]
        )
        assert data["checks"][-1]["name"] == "python_replay"
        assert data["checks"][-1]["passed"]
        assert len(data["operands"]) == len(data["citations"]) == 2
        assert all(
            x["printed_page_number"] == 32
            and x["pdf_page_index"] == 34
            and len(x["bbox"]) == 4
            for x in data["citations"]
        )

    original = evaluator.evaluate

    def wrong_result(tree, facts):
        return replace(original(tree, facts), value=Decimal(33))

    with monkeypatch.context() as patch:
        patch.setattr(evaluator, "evaluate", wrong_result)
        wrong = post(margin).json()
        assert wrong["result"] is None and wrong["status"] == "insufficient_evidence"
        assert [x["name"] for x in wrong["checks"] if not x["passed"]] == [
            "recomputation"
        ]

    with monkeypatch.context() as patch:
        patch.setattr(
            calculate_module,
            "execute_python",
            lambda code: PythonExecution("999", Decimal(999)),
        )
        mismatch = post(margin).json()
        assert mismatch["result"] is None
        assert mismatch["status"] == "insufficient_evidence"
        assert mismatch["python_replay_status"] == "mismatch"
        assert mismatch["checks"][-1]["name"] == "python_replay"
        assert not mismatch["checks"][-1]["passed"]

    with Session(client.app.state.engine) as db:
        f = db.get(Fact, a)
        f.scale = 1000
        db.commit()
        bad_scale = post(margin).json()
        assert not bad_scale["checks"][2]["passed"] and bad_scale["result"] is None
        f.scale = 1000000
        db.commit()
    pdf_path(doc).unlink()
    absent = post(margin).json()
    assert absent["status"] == "insufficient_evidence" and absent["result"] is None
    assert not absent["checks"][1]["passed"]
