"""Portable Fix 1-only positive and semantic adversarial tests.

Real-PDF tests discover fixtures via FINPROOF_DEV_FIXTURES_DIR or the
repository-relative evaluation/phase22c/candidates directory. When optional
PDFs are absent, real-PDF tests skip explicitly while synthetic tests run.
"""

import os
from decimal import Decimal
from pathlib import Path

import pymupdf
import pytest

from app.extraction import extract
from app.filing import basis, cover, has_consolidated_note
from app.models import Document
from app.resolution import _match_fact
from app.verification.checks import read_sources


def _fixtures_dir() -> Path:
    configured = os.getenv("FINPROOF_DEV_FIXTURES_DIR", "").strip()
    if configured:
        return Path(configured)
    return (
        Path(__file__).resolve().parents[2] / "evaluation" / "phase22c" / "candidates"
    )


def _require_fixture(filename: str) -> Path:
    path = _fixtures_dir() / filename
    if not path.exists():
        pytest.skip(
            f"Optional dev fixture {filename} not found under {_fixtures_dir()}. "
            "Set FINPROOF_DEV_FIXTURES_DIR to run real-PDF tests."
        )
    return path


def _extract_page(pdf_path: Path, page_idx: int, statement: str = "income"):
    with pymupdf.open(pdf_path) as pdf:
        pages = [p.get_text() for p in pdf]
        company, form = cover(pages)
        doc = Document(
            document_id=pdf_path.name,
            session_hash="fix1-test",
            filename=pdf_path.name,
            company=company,
        )
        record, facts = extract(
            pdf[page_idx],
            pages[page_idx],
            statement,
            doc,
            form,
            consolidated_filing=has_consolidated_note(pages, form),
            accounting_basis=basis(pages, form),
        )
        sources = read_sources(pdf_path, facts)
        return doc, record, facts, sources


def _by_raw_and_period(facts, raw_text: str, period: str):
    matches = [
        f for f in facts if f.raw_text.strip() == raw_text and f.period == period
    ]
    assert len(matches) == 1, (
        f"Expected 1 fact for {raw_text!r} {period}, got {matches}"
    )
    return matches[0]


def _make_income_pdf(
    rows: list[tuple[str, str, str, float]],
    *,
    caption_scale: str = "(Dollars in millions, except per share amounts)",
    company: str = "Acme Holdings Inc.",
):
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((40, 28), company)
    page.insert_text((40, 44), "Consolidated Statements of Income")
    page.insert_text((40, 60), caption_scale)
    page.insert_text((380, 90), "2025")
    page.insert_text((480, 90), "2024")
    y = 112
    for label, v2025, v2024, x in rows:
        page.insert_text((x, y), label)
        if v2025 != "":
            page.insert_text((380, y), v2025)
        if v2024 != "":
            page.insert_text((480, y), v2024)
        y += 16
    return pdf


def _extract_synth(
    pdf, *, company: str = "Acme Holdings Inc.", doc_id: str = "synth-f1"
):
    doc = Document(
        document_id=doc_id,
        session_hash="fix1-synth",
        filename="synth.pdf",
        company=company,
    )
    page = pdf[0]
    return extract(
        page, page.get_text(), "income", doc, "10-K", consolidated_filing=True
    )


# ---------------------------------------------------------------------------
# Real-PDF positive tests (Fix 1 only; no Fix 2 assertions)
# ---------------------------------------------------------------------------


def test_pg_fy2024_eps_recovered_with_per_share_scale():
    pdf_path = _require_fixture("pg_10k.pdf")
    _, _, facts, sources = _extract_page(pdf_path, 37, "income")
    basic = _by_raw_and_period(facts, "6.18", "FY2024")
    diluted = _by_raw_and_period(facts, "6.02", "FY2024")

    assert (basic.metric_normalized, basic.fact_type, basic.scale, basic.currency) == (
        "eps_basic",
        "per_share",
        1,
        "USD",
    )
    assert basic.value == Decimal("6.18")
    assert (
        diluted.metric_normalized,
        diluted.fact_type,
        diluted.scale,
        diluted.currency,
    ) == ("eps_diluted", "per_share", 1, "USD")
    assert diluted.value == Decimal("6.02")
    assert sources.check([basic, diluted]).passed
    assert (
        _match_fact("eps_basic", "FY2024", facts, set(), "basic eps 2024")[0] is basic
    )
    assert (
        _match_fact("eps_diluted", "FY2024", facts, set(), "diluted eps 2024")[0]
        is diluted
    )


def test_pepsico_fy2024_eps_and_weighted_average_shares():
    pdf_path = _require_fixture("pepsico_10k.pdf")
    _, _, facts, sources = _extract_page(pdf_path, 62, "income")

    basic = _by_raw_and_period(facts, "6.97", "FY2024")
    diluted = _by_raw_and_period(facts, "6.95", "FY2024")
    sh_basic = _by_raw_and_period(facts, "1,373", "FY2024")
    sh_diluted = _by_raw_and_period(facts, "1,378", "FY2024")

    assert (basic.metric_normalized, basic.fact_type, basic.scale) == (
        "eps_basic",
        "per_share",
        1,
    )
    assert (diluted.metric_normalized, diluted.fact_type, diluted.scale) == (
        "eps_diluted",
        "per_share",
        1,
    )
    assert (
        sh_basic.metric_normalized,
        sh_basic.fact_type,
        sh_basic.scale,
        sh_basic.currency,
    ) == (
        "shares_basic",
        "count",
        1_000_000,
        None,
    )
    assert (
        sh_diluted.metric_normalized,
        sh_diluted.fact_type,
        sh_diluted.scale,
        sh_diluted.currency,
    ) == (
        "shares_diluted",
        "count",
        1_000_000,
        None,
    )
    assert sources.check([basic, diluted, sh_basic, sh_diluted]).passed


def test_nike_fy2024_eps_and_preserves_shares():
    pdf_path = _require_fixture("nike_10k.pdf")
    _, _, facts, sources = _extract_page(pdf_path, 59, "income")

    basic = _by_raw_and_period(facts, "3.76", "FY2024")
    diluted = _by_raw_and_period(facts, "3.73", "FY2024")
    sh_basic = _by_raw_and_period(facts, "1,517.6", "FY2024")
    sh_diluted = _by_raw_and_period(facts, "1,529.7", "FY2024")

    assert (basic.metric_normalized, basic.fact_type, basic.scale) == (
        "eps_basic",
        "per_share",
        1,
    )
    assert (diluted.metric_normalized, diluted.fact_type, diluted.scale) == (
        "eps_diluted",
        "per_share",
        1,
    )
    assert (sh_basic.metric_normalized, sh_basic.fact_type, sh_basic.scale) == (
        "shares_basic",
        "count",
        1_000_000,
    )
    assert (sh_diluted.metric_normalized, sh_diluted.fact_type, sh_diluted.scale) == (
        "shares_diluted",
        "count",
        1_000_000,
    )
    assert sources.check([basic, diluted, sh_basic, sh_diluted]).passed


def test_intel_fy2023_weighted_average_shares_and_inline_eps():
    pdf_path = _require_fixture("intel_10k.pdf")
    _, _, facts, sources = _extract_page(pdf_path, 75, "income")

    sh_basic = _by_raw_and_period(facts, "4,190", "FY2023")
    sh_diluted = _by_raw_and_period(facts, "4,212", "FY2023")
    assert (
        sh_basic.metric_normalized,
        sh_basic.fact_type,
        sh_basic.scale,
        sh_basic.currency,
    ) == (
        "shares_basic",
        "count",
        1_000_000,
        None,
    )
    assert (
        sh_diluted.metric_normalized,
        sh_diluted.fact_type,
        sh_diluted.scale,
        sh_diluted.currency,
    ) == (
        "shares_diluted",
        "count",
        1_000_000,
        None,
    )
    eps_rows = [
        f
        for f in facts
        if f.period == "FY2023"
        and "earnings per share attributable to intel" in f.metric_raw.lower()
    ]
    assert len(eps_rows) == 2
    for row in eps_rows:
        expected = "eps_basic" if "basic" in row.metric_raw.lower() else "eps_diluted"
        assert (row.metric_normalized, row.fact_type, row.scale, row.value) == (
            expected,
            "per_share",
            1,
            Decimal("0.40"),
        )
    assert sources.check([sh_basic, sh_diluted, *eps_rows]).passed


# ---------------------------------------------------------------------------
# Phase 2 & Phase 3 synthetic semantic adversarial tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "heading",
    [
        "Earnings per common share:",
        "NET EARNINGS PER COMMON SHARE",
        "Net Income Attributable to Acme Holdings per Common Share",
        "Net earnings per common share (1)",
    ],
)
def test_eps_headings_with_and_without_colon_and_footnote_marker(heading):
    rows = [
        ("Revenues", "1000", "900", 40),
        (heading, "", "", 40),
        ("Basic", "2.50", "2.10", 52),
        ("Diluted", "2.45", "2.05", 52),
    ]
    with _make_income_pdf(rows) as pdf:
        _, facts = _extract_synth(pdf)
    b25 = _by_raw_and_period(facts, "2.50", "FY2025")
    d25 = _by_raw_and_period(facts, "2.45", "FY2025")
    assert (b25.metric_normalized, b25.fact_type, b25.scale) == (
        "eps_basic",
        "per_share",
        1,
    )
    assert (d25.metric_normalized, d25.fact_type, d25.scale) == (
        "eps_diluted",
        "per_share",
        1,
    )
    rev = _by_raw_and_period(facts, "1000", "FY2025")
    assert (rev.metric_normalized, rev.fact_type, rev.scale) == (
        "revenue",
        "monetary",
        1_000_000,
    )


@pytest.mark.parametrize(
    "excluded_heading",
    [
        "Earnings per share from continuing operations",
        "Earnings per share from discontinued operations",
        "Segment earnings per common share",
        "Net income attributable to Beta Corp per common share",
        "Net income attributable to Acme Holdings Retail Subsidiary per common share",
        "Earnings per share attributable to noncontrolling interests",
        "Earnings per share and weighted average shares",
    ],
)
def test_excluded_or_ambiguous_eps_headings_stay_unmapped(excluded_heading):
    rows = [
        ("Revenues", "1000", "900", 40),
        (excluded_heading, "", "", 40),
        ("Basic", "1.20", "1.10", 52),
        ("Diluted", "1.15", "1.05", 52),
    ]
    with _make_income_pdf(rows, company="Acme Holdings Inc.") as pdf:
        _, facts = _extract_synth(pdf, company="Acme Holdings Inc.")
    assert _by_raw_and_period(facts, "1.20", "FY2025").metric_normalized is None
    assert _by_raw_and_period(facts, "1.15", "FY2025").metric_normalized is None


def test_issuer_attributable_eps_heading_with_missing_company_stays_unmapped():
    rows = [
        ("Revenues", "1000", "900", 40),
        ("Net income attributable to Acme Holdings per common share", "", "", 40),
        ("Basic", "2.50", "2.10", 52),
        ("Diluted", "2.45", "2.05", 52),
    ]
    with _make_income_pdf(rows, company="Acme Holdings Inc.") as pdf:
        _, facts = _extract_synth(pdf, company="")
    assert _by_raw_and_period(facts, "2.50", "FY2025").metric_normalized is None
    assert _by_raw_and_period(facts, "2.45", "FY2025").metric_normalized is None


def test_shares_used_in_computing_diluted_eps_maps_to_shares_not_eps():
    rows = [
        ("Revenues", "5000", "4500", 40),
        ("Shares used in computing diluted earnings per share", "", "", 40),
        ("Basic", "12,345", "12,000", 52),
        ("Diluted", "12,678", "12,100", 52),
    ]
    with _make_income_pdf(
        rows, caption_scale="(Dollars in thousands, except per share amounts)"
    ) as pdf:
        _, facts = _extract_synth(pdf)
    sb = _by_raw_and_period(facts, "12,345", "FY2025")
    sd = _by_raw_and_period(facts, "12,678", "FY2025")
    assert (sb.metric_normalized, sb.fact_type, sb.scale, sb.currency) == (
        "shares_basic",
        "count",
        1000,
        None,
    )
    assert (sd.metric_normalized, sd.fact_type, sd.scale, sd.currency) == (
        "shares_diluted",
        "count",
        1000,
        None,
    )


def test_repeated_basic_diluted_conflicting_values_safely_refused():
    rows = [
        ("Revenues", "1000", "900", 40),
        ("Earnings per common share", "", "", 40),
        ("Basic", "2.50", "2.10", 52),
        ("Basic", "2.65", "2.20", 52),
    ]
    with _make_income_pdf(rows) as pdf:
        _, facts = _extract_synth(pdf)
    fact, err = _match_fact("eps_basic", "FY2025", facts, set(), "basic eps 2025")
    assert fact is None
    assert err == "Several facts match. Which statement and scope do you mean?"


@pytest.mark.parametrize(
    "label",
    [
        "Earnings per share attributable to Acme Holdings-basic",
        "Earnings per share attributable to Acme Holdings: basic",
        "Earnings per share attributable to Acme Holdings, basic",
    ],
)
def test_inline_eps_separators_match_parent_only(label):
    rows = [("Revenues", "1000", "900", 40), (label, "1.75", "1.50", 40)]
    with _make_income_pdf(rows, company="Acme Holdings Inc.") as pdf:
        _, facts = _extract_synth(pdf, company="Acme Holdings Inc.")
    f = _by_raw_and_period(facts, "1.75", "FY2025")
    assert (f.metric_normalized, f.fact_type, f.scale) == ("eps_basic", "per_share", 1)


def test_bare_basic_diluted_and_context_leakage_guards():
    rows = [
        ("Revenues", "1000", "900", 40),
        ("Earnings per common share", "", "", 40),
        ("Operating income", "300", "250", 40),
        ("Basic", "150", "140", 52),
        ("Weighted average common shares", "", "", 40),
        ("Other supplemental metrics:", "", "", 40),
        ("Diluted", "160", "145", 52),
    ]
    with _make_income_pdf(rows) as pdf:
        _, facts = _extract_synth(pdf)
    assert _by_raw_and_period(facts, "150", "FY2025").metric_normalized is None
    assert _by_raw_and_period(facts, "160", "FY2025").metric_normalized is None
    # Existing mapping on Operating income must remain intact.
    assert (
        _by_raw_and_period(facts, "300", "FY2025").metric_normalized
        == "operating_income"
    )


def test_negative_and_zero_eps():
    rows = [
        ("Revenues", "1000", "900", 40),
        ("Earnings per common share", "", "", 40),
        ("Basic", "(1.25)", "0.00", 52),
        ("Diluted", "(1.25)", "-", 52),
    ]
    with _make_income_pdf(rows) as pdf:
        _, facts = _extract_synth(pdf)
    b25 = next(
        f for f in facts if f.metric_normalized == "eps_basic" and f.period == "FY2025"
    )
    b24 = _by_raw_and_period(facts, "0.00", "FY2024")
    d24 = _by_raw_and_period(facts, "-", "FY2024")
    assert (b25.value, b25.fact_type, b25.scale) == (Decimal("-1.25"), "per_share", 1)
    assert (b24.value, b24.fact_type, b24.scale) == (Decimal("0.00"), "per_share", 1)
    assert (d24.value, d24.fact_type, d24.scale) == (Decimal(0), "per_share", 1)


def test_eps_heading_does_not_leak_across_page_boundary():
    pdf = _make_income_pdf(
        [
            ("Revenues", "1000", "900", 40),
            ("Earnings per common share", "", "", 40),
        ]
    )
    page2 = pdf.new_page()
    page2.insert_text((40, 28), "Acme Holdings Inc.")
    page2.insert_text((40, 44), "Consolidated Statements of Income")
    page2.insert_text((40, 60), "(Dollars in millions, except per share amounts)")
    page2.insert_text((380, 90), "2025")
    page2.insert_text((480, 90), "2024")
    page2.insert_text((40, 112), "Basic")
    page2.insert_text((380, 112), "2.50")
    page2.insert_text((480, 112), "2.10")
    doc = Document(
        document_id="synth-2p",
        session_hash="fix1-synth",
        filename="synth.pdf",
        company="Acme Holdings Inc.",
    )
    with pdf:
        _, facts2 = extract(
            pdf[1], pdf[1].get_text(), "income", doc, "10-K", consolidated_filing=True
        )
    assert _by_raw_and_period(facts2, "2.50", "FY2025").metric_normalized is None
