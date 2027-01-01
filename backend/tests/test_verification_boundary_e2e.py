"""Verification-boundary and /ask end-to-end safety tests (Team 4, Task 5).

Tests controlled PDF source evidence + valid Decimal arithmetic paired with
incorrect currency or wrong issuer/segment semantics. Uses disposable SQLite
and local temp storage; zero paid provider calls.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pymupdf

from app.calculation_engine.parser import parse
from app.verification.checks import status, verify


def _build_eur_disclosure_pdf(target: Path) -> tuple[Path, list[float], list[float]]:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text(
        (40, 50), "Notes to Consolidated Financial Statements", fontsize=12
    )
    page.insert_text((40, 74), "Note 2 - Revenue", fontsize=11)
    page.insert_text((40, 96), "(in millions EUR)", fontsize=10)
    page.insert_text((320, 120), "2024", fontsize=10)
    page.insert_text((410, 120), "2023", fontsize=10)
    page.insert_text((40, 144), "Product revenue", fontsize=10)
    page.insert_text((320, 144), "500", fontsize=10)
    page.insert_text((410, 144), "400", fontsize=10)
    assert "eur" in page.get_text().lower()
    b_2024 = list(page.search_for("500")[0])
    b_2023 = list(page.search_for("400")[0])
    doc.save(target)
    doc.close()
    return target, b_2024, b_2023


def test_verify_rejects_authentic_eur_disclosure_cells_mislabeled_as_usd(
    tmp_path: Path,
):
    pdf_path, b_2024, b_2023 = _build_eur_disclosure_pdf(tmp_path / "eur_note.pdf")
    f24 = SimpleNamespace(
        fact_id="d_24",
        document_id="doc1",
        company="Acme Corp",
        metric_raw="Product revenue",
        metric_normalized="product_revenue",
        period="FY2024",
        period_type="duration",
        period_start_date=date(2024, 1, 1),
        period_end_date=date(2024, 12, 31),
        value=Decimal(500),
        raw_text="500",
        scale=1000000,
        currency="USD",  # Deliberately wrong: PDF caption is "(in millions €)"
        fact_type="monetary",
        statement="notes",
        section="Revenue",
        scope="consolidated",
        reporting_basis="IFRS",
        restated=False,
        note_number="2",
        row_label="Product revenue",
        extraction_method="pymupdf.disclosures.v1",
        pdf_page_index=0,
        bbox=b_2024,
        qualifiers={},
    )
    f23 = SimpleNamespace(
        **{
            **vars(f24),
            "fact_id": "d_23",
            "period": "FY2023",
            "period_start_date": date(2023, 1, 1),
            "period_end_date": date(2023, 12, 31),
            "value": Decimal(400),
            "raw_text": "400",
            "bbox": b_2023,
        }
    )
    tree = parse("subtract(d_24,d_23)")
    checks = verify(
        tree,
        {"d_24": f24, "d_23": f23},
        pdf_path,
        Decimal(100000000),
    )
    assert status(checks) == "insufficient_evidence"
    failed = {c.name for c in checks if not c.passed}
    assert "source_text" in failed or "units" in failed


def test_ask_rejects_wrong_issuer_and_segment_on_real_disclosure_pdf(
    client, tmp_path: Path
):
    from tests.test_phase16b import _build_synthetic_disclosure_pdf

    pdf_path = _build_synthetic_disclosure_pdf(tmp_path / "synth_e2e.pdf")
    headers = {"X-Session-Id": "team4-e2e-boundary"}
    up = client.post(
        "/documents",
        headers=headers,
        files={"file": ("synth_e2e.pdf", pdf_path.read_bytes(), "application/pdf")},
    )
    assert up.status_code == 202, up.text
    doc_id = up.json()["document_id"]

    for q in (
        "What was Microsoft raw materials inventory in Note 5 for FY2026?",
        "What was EMEA segment raw materials inventory in Note 5 for FY2026?",
    ):
        resp = client.post(
            "/ask",
            headers=headers,
            json={"document_id": doc_id, "question": q},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "insufficient_evidence", body
