from collections import Counter
from datetime import date
from decimal import Decimal

import pymupdf
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.extraction import index_statements
from app.metrics import lookup, parse_value, taxonomy
from app.models import Document, Fact
from app.seed import REPORT
from evaluation.extraction_audit.export import check, export, metric_key, stratified
from evaluation.extraction_audit.score import read, score


def test_aliases():
    for statement, metrics in taxonomy.items():
        for metric, names in metrics.items():
            for alias in [metric, *names]:
                assert lookup(statement, "", alias.upper()) == metric
    assert lookup("income", "Earnings per share:", "Basic") == "eps_basic"
    assert (
        lookup("income", "Shares used in computing earnings per share:", "Basic")
        == "shares_basic"
    )
    assert lookup("income", "", "Unclassified") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("$ (1,234.50)", "-1234.50"),
        ("—", "0"),
        ("–", "0"),
        ("1.25%", "1.25"),
        ("1,23", None),
        ("Note 1", None),
    ],
)
def test_decimal(raw, expected):
    assert parse_value(raw) == (Decimal(expected) if expected else None)


def fixture():
    with pymupdf.open() as pdf:
        p = pdf.new_page()
        p.insert_font(fontname="FixtureFont", fontbuffer=pymupdf.Font("helv").buffer)
        p.insert_text((40, 40), "Income statement")
        p.insert_text((40, 60), "(In thousands)")
        for x in (40, 260, 360, 460):
            p.draw_line((x, 100), (x, 220))
        for y in range(100, 221, 30):
            p.draw_line((40, y), (460, y))
        for i, row in enumerate(
            [
                ("Metric", "2025", "2024"),
                ("Revenue", "1,234", "900"),
                ("Mystery line", "(12)", "—"),
                ("Net income", "201", "160"),
            ]
        ):
            for x, word in zip((45, 280, 380), row, strict=True):
                p.insert_text((x, 120 + 30 * i), word, fontname="FixtureFont")
        return pdf.tobytes()


def submit(client, data):
    response = client.post(
        "/documents",
        headers={"X-Session-Id": "test"},
        files={"file": ("report.pdf", data, "application/pdf")},
        data={"company": "Example"},
    )
    assert response.status_code == 202, response.text
    return response.json()["document_id"]


def test_generated(client):
    key = submit(client, fixture())
    with Session(client.app.state.engine) as db:
        doc = db.get(Document, key)
        assert doc.status == "ready"
        assert len(doc.statements[0]["cells"]) == 12
        rows = db.scalars(
            select(Fact).filter_by(document_id=key).order_by(Fact.row, Fact.col)
        ).all()
        assert len(rows) == 6
        assert rows[0].metric_normalized == "revenue"
        assert rows[0].scale == 1000 and rows[0].period == "FY2025"
        assert rows[0].printed_page_number is None and rows[0].period_end_date is None
        assert rows[2].metric_normalized is None and rows[2].raw_text == "(12)"
        assert rows[2].value == Decimal(-12) and rows[3].value == 0
        assert rows[2].row == 2 and rows[2].col == 1 and len(rows[2].bbox) == 4


def test_apple(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    engine = client.app.state.engine
    key = submit(client, REPORT.read_bytes())
    with Session(engine) as db, pymupdf.open(REPORT) as pdf:
        doc = db.get(Document, key)
        assert doc.status == "ready"
        assert [
            (s["statement"], s["pdf_page_index"], s["printed_page_number"])
            for s in doc.statements
        ] == [("income", 34, 32), ("balance", 36, 34), ("cash_flow", 38, 36)]
        query = (
            select(Fact)
            .filter_by(document_id=key)
            .order_by(Fact.pdf_page_index, Fact.row, Fact.col)
        )
        rows = db.scalars(query).all()
        assert any(
            f.metric_normalized == "revenue"
            and f.period_end_date == date(2026, 9, 26)
            and f.value == Decimal(478834)
            and f.scale == 1000000
            for f in rows
        )
        assert any(
            f.pdf_page_index == 38
            and f.row == 0
            and "beginning balances" in f.metric_raw
            for f in rows
        )
        assert {f.scale for f in rows if f.metric_normalized == "shares_basic"} == {
            1000
        }
        assert {f.scale for f in rows if f.metric_normalized == "eps_basic"} == {1}
        assert any(f.metric_normalized is None for f in rows)
        ids = [r.fact_id for r in rows]
        pages = doc.page_text
        db.commit()
        index_statements(engine, key, pdf, pages)
        rows = db.scalars(query).all()
        assert [r.fact_id for r in rows] == ids
        out = tmp_path / "kit"
        export(pdf, doc, rows, out)
        sample = read(out / "audit.csv")
        population = read(out / "facts.csv")
        assert len(population) == len(ids)
        assert {r["section"] for r in population if r["metric_raw"] == "Other"} == {
            "operating",
            "investing",
            "financing",
        }
        assert Counter(r["statement"] for r in sample) == {
            "income": 15,
            "balance": 14,
            "cash_flow": 21,
        }
        # The improved taxonomy leaves only nine unmapped facts in this filing.
        unmapped = {r["fact_id"] for r in population if not r["metric_normalized"]}
        assert len(unmapped) == 9
        assert unmapped == {r["fact_id"] for r in sample if not r["metric_normalized"]}
        equity = [
            r
            for r in population
            if r["metric_normalized"] == "common_stock_and_additional_paid_in_capital"
        ]
        assert {(r["period"], r["value"], r["scale"]) for r in equity} == {
            ("FY2026", "104815", "1000000"),
            ("FY2025", "93568", "1000000"),
        }
        assert [r["fact_id"] for r in sample] == [
            r["fact_id"] for r in stratified(population)
        ]
        assert (out / "README.md").is_file()
        assert score(population, sample)["key_metric_coverage"]["FY2024"][
            "not_applicable"
        ] == ["equity", "total_assets", "total_liabilities"]
        assert len(sample) == len({r["fact_id"] for r in sample}) == 50
        assert all(
            not r["human_verdict"] and (out / r["crop"]).is_file() for r in sample
        )
        assert score(population, sample)["human_precision"] == "pending reviewer"
        bad = rows[0]
        bad.bbox = [-1, 0, 30, 5]
        bad.raw_text = "(1234567890123)"
        bad.scale = 7
        assert not any(
            check(bad, pdf[bad.pdf_page_index], {metric_key(bad): {1, 2}}).values()
        )


def test_score():
    population = [
        {"fact_id": str(i), "metric_normalized": "revenue", "period": "FY2025"}
        for i in range(2)
    ]
    sample = [
        {"fact_id": "0", "human_verdict": "correct"},
        {"fact_id": "1", "human_verdict": "wrong_scale"},
    ]
    report = score(population, sample)
    assert report["human_precision"] == 0.5
    assert report["by_error"]["wrong_scale"]["count"] == 1
    assert report["key_metric_coverage"]["FY2025"]["present"] == 1
    with pytest.raises(ValueError):
        score(population, sample[:1])


@pytest.mark.parametrize(
    ("label", "balance", "movement"),
    [
        (
            "Vendor non-trade receivables",
            "vendor_non_trade_receivables",
            "change_in_vendor_non_trade_receivables",
        ),
        ("Accounts payable", "payables", "change_in_accounts_payable"),
        ("Accounts receivable, net", "receivables", "change_in_accounts_receivable"),
        ("Inventories", "inventory", "change_in_inventories"),
    ],
)
def test_balance_vs_movement(label, balance, movement):
    assert lookup("balance", "", label) == balance
    assert lookup("cash_flow", "operating", label) == movement


def test_conflicts_preserve_same_section_disagreements():
    def other(statement, section):
        return Fact(
            statement=statement,
            section=section,
            metric_raw="Other",
            period="FY2025",
            scope="consolidated",
            bbox=[1, 1, 12, 12],
            value=Decimal(1),
            raw_text="1",
            fact_type="monetary",
            scale=1000,
        )

    f = other("cash_flow", "operating")
    key = metric_key(f)
    assert key != metric_key(other("cash_flow", "investing"))
    assert key != metric_key(other("cash_flow", "financing"))
    assert key != metric_key(other("balance", "operating"))
    assert key == metric_key(other("cash_flow", "operating"))
    with pymupdf.open(stream=fixture(), filetype="pdf") as pdf:
        assert not check(f, pdf[0], {key: {1000, 2000}})["no_conflict"]
        assert check(f, pdf[0], {key: {1000}})["no_conflict"]


def test_missing_metric_vs_absent_year():
    from evaluation.extraction_audit.score import coverage

    facts = [
        {"statement": "income", "period": "FY2024", "metric_normalized": "revenue"}
    ]
    report = coverage(facts, [{"statement": "balance", "periods": ["FY2025"]}])
    assert report["FY2024"]["cells"]["total_assets"] == "not_applicable"
    assert report["FY2024"]["total"] == 9
    assert report["FY2024"]["cells"]["gross_profit"] == "missing"
    assert report["FY2025"]["cells"]["total_assets"] == "missing"
    assert report["FY2024"]["cells"]["capex"] == "missing"


def test_original_apple_sample_quota():
    kit = REPORT.parents[2] / "evaluation/extraction_audit/apple"
    sample = read(kit / "audit.csv")
    population = read(kit / "facts.csv")
    assert sum(not r["metric_normalized"] for r in sample) >= 10
    assert [r["fact_id"] for r in sample] == [
        r["fact_id"] for r in stratified(population)
    ]
    assert all(not r["human_verdict"] for r in sample)


def test_combined_equity_label():
    label = "Common stock and additional paid-in capital, $0.01 par value: 3,000 shares"
    assert lookup("balance", "", label) == "common_stock_and_additional_paid_in_capital"
    assert lookup("cash_flow", "", label) is None
    assert lookup("balance", "", "Common stock, $0.01 par value") is None
    assert lookup("balance", "", "Additional paid-in capital") is None


def test_grid_word_prefix_recovery_uses_visible_source_word():
    from app.extraction import row_label

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 80), "Total current liabilities")
        page.insert_text((320, 80), "123")
        page.insert_text((40, 100), "Other liabilities")
        words = page.get_text("words", sort=True)
        first = next(w for w in words if w[4] == "Total")
        cell = [
            first[0] + 3,
            first[1] - 1,
            250,
            first[3] + 1,
        ]
        amount = (300, cell[1], 360, cell[3])
        items = [("otal current liabilities", cell), ("123", amount)]
        label = row_label(items, words)
        assert label == "Total current liabilities"
        assert lookup("balance", "", label) == "current_liabilities"

        # No reconstruction unless the remaining source text matches exactly.
        items[0] = ("otal noncurrent liabilities", cell)
        assert row_label(items, words) == "otal noncurrent liabilities"

        # A word wholly inside the cell is not proof of clipping.
        items[0] = ("otal current liabilities", [first[0] - 1, *cell[1:]])
        assert row_label(items, words) == "otal current liabilities"

        # Do not invent a missing word from a neighboring row.
        items[0] = (
            "otal current liabilities",
            [cell[0], cell[1] + 20, cell[2], cell[3] + 20],
        )
        assert row_label(items, words) == "otal current liabilities"


@pytest.mark.parametrize("abbreviation", ["PP&E", "PPE"])
def test_capex_exact_parenthetical_abbreviation(abbreviation):
    label = f"Purchases of property, plant and equipment ({abbreviation})"
    assert lookup("cash_flow", "investing", label) == "capex"
    assert lookup("balance", "", label) is None
    assert lookup("cash_flow", "investing", f"Proceeds from {label}") is None
    assert lookup("cash_flow", "investing", label + " excluding subsidiaries") is None
    # Preserve the source's cash-outflow convention rather than negating it.
    assert parse_value("(1,250)") == Decimal(-1250)


def test_merchandise_inventories_are_exact_primary_balance_sheet_alias():
    assert lookup("balance", "", "Merchandise inventories") == "inventory"
    assert lookup("balance", "", "Noncurrent merchandise inventories") is None
    assert (
        lookup("balance", "", "Merchandise inventories excluding consignment") is None
    )
    assert lookup("cash_flow", "", "Merchandise inventories") is None


def test_total_cost_of_revenue_is_not_a_component_or_adjusted_total():
    assert lookup("income", "", "Total cost of revenue") == "cost_of_revenue"
    assert lookup("income", "", "Cost of revenue product") == "product_cost"
    assert lookup("income", "", "Total cost of revenue excluding taxes") is None
    assert lookup("balance", "", "Total cost of revenue") is None
