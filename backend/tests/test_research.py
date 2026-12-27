from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.disclosures import reconcile
from app.models import Fact
from app.research import difference, search
from app.seed import REPORT


def test_groups_and_refuse_wrong_year_units_or_total():
    fact = SimpleNamespace(
        fact_type="monetary",
        currency="USD",
        scale=1000000,
        metric_raw="Inventories (Note 2)",
        value=Decimal(8),
        period="FY2024",
    )
    table = "(Dollars in millions)\n2024\n2023\nMaterials:\nRaw\n3\n1\nFinished:\nGoods\n5\n3\nTotal inventories\n8\n4"
    rows = reconcile(fact, table)
    assert rows[1].path == ["Finished", "Goods"]
    for bad in (
        table.replace("2024", "2025"),
        table.replace("millions", "thousands"),
        table.replace("5", "4"),
        table + "\n" + table,
    ):
        assert reconcile(fact, bad) is None


def test_semantic_search_and_scope():
    assert (
        search(["Other", "Lawsuits are pending."], "litigation")[0].pdf_page_index == 1
    )
    assert not search(["Sales"], "regulatory")
    params = {
        "metric_normalized": "inventory",
        "fact_type": "monetary",
        "currency": "USD",
        "statement": "balance",
        "section": None,
        "scope": "group",
        "period": "FY2024",
        "period_type": "annual",
        "period_start_date": None,
        "period_end_date": "2024-12-31",
        "restated": False,
        "reporting_basis": "GAAP",
    }
    a = SimpleNamespace(document_id="a", scale=1000, value=Decimal(1500), **params)
    b = SimpleNamespace(document_id="b", scale=1000000, value=Decimal(1), **params)
    assert difference(a, b) == ("500,000 USD", None)
    for attr, val in [
        ("period", "FY2023"),
        ("restated", True),
        ("currency", "INR"),
        ("scope", "segment"),
        ("metric_normalized", "cash"),
    ]:
        assert difference(a, SimpleNamespace(**(vars(b) | {attr: val})))[0] is None


def test_research_live(client, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "26214400")
    owner = {"X-Session-Id": "one"}

    def choose(pdf, metric, period):
        res = client.post(
            "/documents", headers=owner, files={"file": (pdf.name, pdf.read_bytes())}
        )
        doc = res.json()["document_id"]
        with Session(client.app.state.engine) as db:
            f = db.scalar(
                select(Fact).filter_by(
                    document_id=doc, metric_normalized=metric, period=period
                )
            )
            return {"document_id": doc, "fact_id": f.fact_id}

    a = choose(REPORT, "revenue", "FY2026")
    b = choose(REPORT.with_name("jnj-2024.pdf"), "inventory", "FY2024")
    body = {"selections": [a, b], "query": "legal proceedings"}

    def post():
        return client.post("/research", headers=owner, json=body)

    assert (
        client.post("/research", headers={"X-Session-Id": "two"}, json=body).status_code
        == 404
    )
    result = post().json()
    assert result["difference"] is None and result["caution"]
    x, y = result["reports"]
    assert x["passages"] and len(x["steps"]) == 2
    assert x["steps"][1]["answer"] == "48.79%"
    detail = next(n for n in y["notes"] if n["marker"] == "Note 3")
    assert detail["pdf_page_index"] == 69
    assert [p["raw_text"] for p in detail["breakdown"]] == ["$2,337", "2,815", "7,292"]
    with Session(client.app.state.engine) as db:
        db.get(Fact, a["fact_id"]).raw_text = "corrupted"
        db.commit()
    assert post().status_code == 409
    b["fact_id"] = a["fact_id"]
    body["selections"] = [b]
    assert post().status_code == 404


def test_reference_retrieval_does_not_consume_annotations():
    from evaluation.finqa_retrieval import retrieve

    results = retrieve(
        "sales", [["Company", "Year"], ["Revenue", "12"]], ["Interest expense"]
    )
    assert results == ["table_1"]


def test_synonyms_count_once_in_concept_similarity():
    from app.retrieval import rank

    assert rank("turnover", ["revenue sales unrelated", "sales"]) == [1, 0]



def test_revenue_recognition_search_prefers_policy_over_legal_and_tax_mentions():
    pages = [
        (
            "Legal Proceedings\nThe company is defending litigation that references revenue "
            "recognition practices and customer claims."
        ),
        (
            "Note 1\nSummary of Significant Accounting Policies\nRevenue Recognition\n"
            "We recognize revenue when control of promised goods and services transfers "
            "to the customer."
        ),
        (
            "Income Taxes\nThe tax authorities are reviewing the company's revenue and "
            "deductions in an ongoing examination."
        ),
    ]
    results = search(pages, "Apple revenue recognition policy")
    assert results
    assert results[0].pdf_page_index == 1
    assert "Revenue Recognition" in results[0].text
