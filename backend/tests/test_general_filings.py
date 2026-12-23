from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.filing import cover, currency
from app.models import Fact
from app.seed import REPORT


def test_cover_requires_registrant_and_form():
    assert cover(["Annual report\nExample Inc."]) == ("", None)
    assert cover(
        [
            "Securities and Exchange Commission\nForm 10-K\nExample Inc.\n(Exact name of registrant)"
        ]
    ) == ("Example Inc.", "10-K")
    assert currency("Canadian dollars in millions", "$", "10-K") is None
    assert currency("Millions", "$", None) is None


@pytest.mark.parametrize(
    ("name", "issuer", "revenue", "month"),
    [
        ("microsoft-2025", "Microsoft", 281724, 6),
        ("walmart-2025", "Walmart", 680985, 1),
    ],
)
def test_development_upload(client, monkeypatch, name, issuer, revenue, month):
    data = REPORT.with_name(name + ".pdf").read_bytes()
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(len(data)))
    headers = {"X-Session-Id": "filings"}
    upload = client.post(
        "/documents",
        files={"file": ("unknown.pdf", data)},
        headers=headers,
        data={"company": "Wrong issuer"},
    )
    assert upload.status_code == 202
    (doc,) = client.get("/documents", headers=headers).json()
    assert doc["company"].lower().startswith(issuer.lower()) and doc["form"] == "10-K"
    with Session(client.app.state.engine) as db:
        facts = list(db.scalars(select(Fact).filter_by(document_id=doc["document_id"])))
        assert {f.statement for f in facts} == {"income", "balance", "cash_flow"}
        (row,) = [
            f
            for f in facts
            if f.metric_normalized == "revenue" and f.period == "FY2025"
        ]
        assert row.period_end_date.month == month and row.value == revenue

    def ask(q):
        response = client.post(
            "/ask",
            headers=headers,
            json={"document_id": doc["document_id"], "question": q},
        )
        assert response.status_code == 200
        return response.json()

    answer = ask(f"{issuer} revenue FY2025")
    assert answer["status"] == "verified"
    assert Decimal(answer["result"]["value"]) == revenue * 1000000
    assert ask("Apple revenue FY2025")["status"] == "insufficient_evidence"
    if issuer == "Walmart":
        assert Decimal(ask("Net sales FY2025")["result"]["value"]) == 674538000000


def test_explicit_crore_and_indian_grouping():
    from app.metrics import parse_value, units
    from app.verification.checks import valid_unit

    assert parse_value("(1,23,456)") == -123456
    caption = "(in ₹ crore)"
    assert currency(caption, "", None) == "INR"
    assert units(caption, None, "1,23,456") == ("monetary", 10000000)
    f = Fact(
        value=Decimal(123456),
        raw_text="1,23,456",
        currency="INR",
        fact_type="monetary",
        scale=10000000,
    )
    assert valid_unit(f, caption)
    assert not valid_unit(f, "USD millions")
    f.scale = 1000000
    assert not valid_unit(f, caption)
