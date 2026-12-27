from decimal import Decimal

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
    assert all(len(x["checks"]) == 8 for x in results[:2])
    assert all(x["checks"][-1]["name"] == "python_replay" for x in results[:2])
    assert all(x["checks"][-1]["passed"] for x in results[:2])
    with Session(client.app.state.engine) as db:
        db.get(Fact, income).raw_text = "tampered"
        db.commit()
    first, second = batch([margin, growth]).json()
    assert not first["checks"][1]["passed"] and first["result"] is None
    assert second["status"] == "verified"


def test_order_filters_and_composition(client, apple):
    url = f"/documents/{apple}/facts"
    assert client.get(url, headers=OTHER).status_code == 404

    def get(**params):
        response = client.get(url, headers=OWNER, params=params)
        assert response.status_code == 200
        return response.json()

    def lines(data):
        return [
            row
            for stmt in data["statements"]
            for section in stmt["sections"]
            for row in section["rows"]
        ]

    data = get()
    assert data["periods"] == ["FY2026", "FY2025", "FY2024"]
    assert [s["statement"] for s in data["statements"]] == [
        "income",
        "balance",
        "cash_flow",
    ]
    assert any(row["metric"] is None for row in lines(data))
    assert all(row["metric"] for row in lines(get(mapped_only=True)))
    assert lines(get(period="FY2024", statement="balance")) == []
    balance = lines(get(statement="balance"))
    assert [r["row"] for r in balance] == sorted(r["row"] for r in balance)
    assert all(len(r["cells"]) == 2 for r in balance)
    retained = next(r for r in balance if r["metric"] == "retained_earnings")
    assert [c["raw_text"] for c in retained["cells"]] == ["13,700", "(14,264)"]
    assert retained["unavailable"] == "n/a" and retained["change_program"] is None

    def value(metric):
        return Decimal(
            next(
                c["usd_millions"]
                for r in balance
                if r["metric"] == metric
                for c in r["cells"]
                if c["period"] == "FY2026"
            )
        )

    assert value("current_assets") == 173857
    assert value("noncurrent_assets") == 230691
    assert value("current_liabilities") == 169915
    assert value("noncurrent_liabilities") == 122540
    assert value("equity") == 112093
    assets = value("current_assets") + value("noncurrent_assets")
    liabilities = value("current_liabilities") + value("noncurrent_liabilities")
    assert liabilities == value("total_liabilities") == 292455
    assert assets == value("total_assets") == liabilities + value("equity") == 404548
    filtered = lines(get(statement="income", metric="net_income", period="FY2026"))
    assert len(filtered) == len(filtered[0]["cells"]) == 1
    assert filtered[0]["cells"][0]["raw_text"] == "132,175"
    latest = {r["metric"]: r["cells"][0] for r in lines(data)}
    assert latest["term_debt_issuance_net"]["display"] == "—"
    assert latest["eps_diluted"]["display"] == "8.98"
    assert latest["shares_basic"]["scale"] == 1000


def test_zero_base_cannot_generate_growth():
    from app.statements import change

    facts = [
        Fact(period=year, metric_normalized="revenue", value=Decimal(value))
        for year, value in [("FY2026", "10"), ("FY2025", "0")]
    ]
    assert change(facts, ["FY2026", "FY2025"]) == (None, "n/a")
