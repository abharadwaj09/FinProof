"""Unit tests for Phase 22I extraction diagnostics and adaptive evidence retrieval."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from app.diagnostics import (
    adaptive_retrieve_candidates,
    diagnose_extraction,
    semantic_compatibility_check,
)
from app.disclosures import _detect_scale_currency, _parse_note_heading


def _disc(**kwargs):
    defaults = {
        "disclosure_id": "d1",
        "document_id": "doc1",
        "evidence_type": "note_table_row",
        "source_section": "notes",
        "note_number": "10",
        "note_title": "NOTE 10 SHORT-TERM AND LONG-TERM DEBT",
        "subsection_title": "DEBT DUE WITHIN ONE YEAR",
        "row_label": "Commercial paper",
        "col_label": "2024",
        "metric_key": None,
        "period": "FY2024",
        "currency": "USD",
        "scale": 1000000,
        "raw_value": "3,327",
        "numeric_value": Decimal(3327),
        "pdf_page_index": 62,
        "scope": "consolidated",
        "text": "Commercial paper 3,327",
        "qualifiers": {},
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_multiline_note_heading_parsing():
    assert _parse_note_heading("NOTE 10 SHORT-TERM AND LONG-TERM DEBT", True) == (
        "10",
        "NOTE 10 SHORT-TERM AND LONG-TERM DEBT",
    )
    assert _parse_note_heading("NOTE 10", True) is None


def test_detect_scale_currency_ignores_foreign_debt_labels():
    # Incidental "EUR note" tranche label inside a USD-reported debt schedule must stay USD.
    caption = "TOTAL $ 7,191 $ 10,229 ... 1.13% EUR note due November 2023 1,359"
    assert _detect_scale_currency(caption, "USD", 1_000_000) == ("USD", 1_000_000)
    # Explicit EUR reporting scale still switches cleanly to EUR.
    assert _detect_scale_currency(
        "Consolidated income statement (in € millions)", "USD", 1_000_000
    ) == ("EUR", 1_000_000)


def test_diagnose_extraction_reports_gaps():
    facts = [
        SimpleNamespace(
            statement="income",
            pdf_page_index=10,
            period="FY2024",
            currency="USD",
            scale=1000000,
        ),
        SimpleNamespace(
            statement="income",
            pdf_page_index=10,
            period=None,
            currency="USD",
            scale=1000000,
        ),
    ]
    discs = [_disc(metric_key=None), _disc(disclosure_id="d2", numeric_value=None)]
    pages = [""] * 12
    pages[11] = (
        "Consolidated Statement of Cash Flows\n"
        "Net income 1,000 2,000 3,000\n"
        "Depreciation 4,000 5,000 6,000\n"
    )
    diag = diagnose_extraction(facts, discs, pages)
    assert "balance" in diag.missing_statements
    assert "cash_flow" in diag.missing_statements
    assert diag.unrecognized_statement_pages == [11]
    assert diag.facts_missing_metadata == 1
    assert diag.ambiguous_table_rows == 1
    assert diag.unresolved_labels == 2


def test_semantic_compatibility_rejects_mismatched_accounting_definitions():
    net_item = _disc(row_label="Net revenue", subsection_title="", note_title="Note 2")
    assert (
        semantic_compatibility_check("What was gross revenue?", net_item)
        == "gross_vs_net_mismatch"
    )

    adj_item = _disc(
        row_label="Adjusted operating profit", subsection_title="", note_title="Note 3"
    )
    assert (
        semantic_compatibility_check("What was operating profit?", adj_item)
        == "adjusted_vs_reported_mismatch"
    )
    assert (
        semantic_compatibility_check("What was adjusted operating profit?", adj_item)
        is None
    )

    seg_item = _disc(row_label="North America segment revenue", source_section="income")
    assert (
        semantic_compatibility_check("What was total revenue?", seg_item)
        == "consolidated_vs_segment_mismatch"
    )

    noncash_item = _disc(
        row_label="Non-cash additions from acquisitions to PP&E", source_section="notes"
    )
    assert (
        semantic_compatibility_check(
            "What were capital expenditures in FY2024?", noncash_item
        )
        == "cash_capex_vs_noncash_asset_mismatch"
    )


def test_adaptive_retrieve_candidates_classifies_outcomes():
    cp = _disc(note_number="10")
    res_ok = adaptive_retrieve_candidates(
        [cp], "commercial paper in FY2024", period="FY2024", note_number="10"
    )
    assert res_ok.outcome == "candidate_found"
    assert len(res_ok.candidates) == 1

    mis_tagged = _disc(note_number="9")
    res_gap = adaptive_retrieve_candidates(
        [mis_tagged],
        "According to Note 10, commercial paper",
        period="FY2024",
        note_number="10",
    )
    assert res_gap.outcome == "extraction_gap"

    adj_only = _disc(row_label="Adjusted core commercial paper", note_number="10")
    res_incompat = adaptive_retrieve_candidates(
        [adj_only], "commercial paper in FY2024", period="FY2024", note_number="10"
    )
    assert res_incompat.outcome == "semantically_incompatible"

    res_absent = adaptive_retrieve_candidates(
        [cp], "cryptocurrency holdings", period="FY2024"
    )
    assert res_absent.outcome == "absent_from_source"
