"""Phase 22 regression tests for numerical accuracy and hallucination resistance."""

from datetime import date
from decimal import Decimal

from app.ask import _match_hierarchical_statement_fact
from app.models import DisclosureItem, Fact
from app.question_parser.disclosure_plan import plan_disclosure
from app.question_parser.rules import Catalog, RuleParser
from app.verification.question import disclosure_question_check


def _fact(
    fid: str,
    *,
    metric_raw: str,
    metric_norm: str | None = None,
    section: str | None = None,
    statement: str = "balance",
    period: str = "FY2024",
    value: str = "100",
    currency: str = "USD",
    scale: int = 1_000_000,
) -> Fact:
    return Fact(
        fact_id=fid,
        document_id="doc-1",
        company="Test Corp",
        statement=statement,
        section=section,
        metric_raw=metric_raw,
        metric_normalized=metric_norm,
        value=Decimal(value),
        raw_text=value,
        scale=scale,
        currency=currency,
        fact_type="monetary",
        period=period,
        period_start_date=None,
        period_end_date=date(2024, 12, 31),
        period_type="instant" if statement == "balance" else "duration",
        scope="consolidated",
        reporting_basis="US GAAP",
        restated=False,
        pdf_page_index=0,
        printed_page_number=1,
        table_id="t1",
        row=0,
        col=1,
        bbox=[10.0, 10.0, 40.0, 20.0],
        extraction_method="pymupdf.tables.v1",
        extraction_confidence=0.95,
    )


def _disc(
    did: str,
    *,
    note: str = "11",
    row_label: str = "Commercial paper",
    period: str = "FY2024",
    value: str = "1139",
    currency: str = "USD",
    scale: int = 1_000_000,
) -> DisclosureItem:
    return DisclosureItem(
        disclosure_id=did,
        document_id="doc-1",
        evidence_type="footnote_table_cell",
        source_section="notes",
        note_number=note,
        note_title=f"Note {note}",
        subsection_title=None,
        table_id=f"note:{note}:0:0",
        row_label=row_label,
        col_label=period,
        metric_key="footnote_item",
        text=value,
        numeric_value=Decimal(value),
        unit=currency,
        currency=currency,
        scale=scale,
        period=period,
        scope="consolidated",
        qualifiers=None,
        pdf_page_index=5,
        printed_page_number=6,
        bbox=[10.0, 10.0, 40.0, 20.0],
        extraction_method="pymupdf.disclosures.v1",
        extraction_confidence=0.95,
    )


def test_current_ratio_and_grow_verb():
    cat = Catalog(
        metrics=("revenue", "current_assets", "current_liabilities"),
        periods=("FY2024", "FY2023"),
    )
    p1 = RuleParser().parse("What was Test Corp current ratio in FY2024?", cat)
    assert p1.intent == "calculation"
    assert p1.family == "current_ratio"
    assert p1.expression is not None

    p2 = RuleParser().parse(
        "By what percentage did Test Corp revenue grow in FY2024 compared to FY2023?",
        cat,
    )
    assert p2.intent == "calculation"
    assert p2.operation == "percent_change"


def test_current_ratio_refuses_when_missing_operand():
    cat = Catalog(metrics=("current_assets",), periods=("FY2024",))
    p = RuleParser().parse("What was Test Corp current ratio in FY2024?", cat)
    assert p.needs_clarification is True
    assert p.expression is None


def test_hierarchical_statement_lookup_and_safety_guards():
    rows = [
        _fact(
            "f1",
            metric_raw="Machinery, Energy & Transportation",
            section="Long-term debt due after one year",
            value="8564",
        ),
        _fact(
            "f2",
            metric_raw="Machinery, Energy & Transportation",
            section="Long-term debt due within one year",
            value="46",
        ),
    ]
    hit = _match_hierarchical_statement_fact(
        "What was Test Corp Machinery, Energy & Transportation long-term debt due after one year as of December 31, 2024?",
        "Test Corp",
        rows,
    )
    assert hit is not None and hit.fact_id == "f1"

    # Refuses missing period
    assert (
        _match_hierarchical_statement_fact(
            "What was Test Corp Machinery, Energy & Transportation long-term debt due after one year?",
            "Test Corp",
            rows,
        )
        is None
    )
    # Refuses guidance / forecast
    assert (
        _match_hierarchical_statement_fact(
            "What was Test Corp Machinery, Energy & Transportation long-term debt due after one year guidance in 2024?",
            "Test Corp",
            rows,
        )
        is None
    )


def test_percentage_of_footnote_never_falls_back_to_single_lookup():
    items = [_disc("d1", note="11", row_label="Commercial paper", value="1139")]
    # No matching denominator fact -> must refuse, NOT return 1139 as a lookup!
    plan = plan_disclosure(
        "What percentage of Test Corp loans and notes payable in FY2024 was commercial paper per Note 11?",
        "Test Corp",
        [],
        items,
    )
    assert plan.mode == "refusal"

    # Even if forced through disclosure_question_check without a formula, must refuse!
    chk = disclosure_question_check(
        "What percentage of Test Corp loans and notes payable in FY2024 was commercial paper per Note 11?",
        "Test Corp",
        [],
        items,
        ["d1"],
        None,
    )
    assert chk.passed is False


def test_general_footnote_lookup_refuses_incompatible_currency_or_tie():
    items = [
        _disc(
            "d1",
            note="10",
            row_label="Operating lease liabilities",
            value="1213",
            currency="USD",
        ),
        _disc(
            "d2",
            note="10",
            row_label="Operating lease liabilities",
            value="999",
            currency="EUR",
        ),
    ]
    plan = plan_disclosure(
        "According to Note 10, what were Test Corp operating lease liabilities as of December 31, 2024?",
        "Test Corp",
        [],
        items,
    )
    assert plan.mode == "refusal"


def test_gemini_404_is_non_retryable_and_opens_circuit_breaker(monkeypatch):
    import httpx

    from app.question_parser import llm

    llm.reset_circuit_breaker()
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("LLM_API_KEY", "fake-key-for-mock-test")

    calls = {"count": 0}

    def fake_post(*args, **kwargs):
        calls["count"] += 1
        req = httpx.Request("POST", args[0])
        return httpx.Response(404, json={"error": {"status": "NOT_FOUND"}}, request=req)

    monkeypatch.setattr(httpx, "post", fake_post)
    cat = Catalog(metrics=("revenue",), periods=("FY2024",))

    p1 = llm.LLMParser()
    p1.parse("What was Test Corp revenue in FY2024?", cat)
    assert calls["count"] == 1
    assert p1.trace["fallback"] == "http_404"

    # Second call must be blocked immediately by the 404 circuit breaker (no HTTP request!)
    p2 = llm.LLMParser()
    p2.parse("What was Test Corp revenue in FY2024?", cat)
    assert calls["count"] == 1
    assert p2.trace["fallback"] == "model_unavailable_circuit_open"

    llm.reset_circuit_breaker()
