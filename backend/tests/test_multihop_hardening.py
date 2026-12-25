"""Phase 16A Hardening Tests:
- 12 adversarial mocked-LLM semantic verification attacks (Section 3)
- Debt & commercial paper semantics + double-counting prevention (Section 4)
- Quick ratio definitions, prepaid/missing components & caveats (Section 5)
- Reversed comparison period ordering, span limits, FCF signs, INR crore scale (Section 6)
- All 12 intermediate-step metadata tampering checks & untrusted prose safety (Section 7)
- Percentage-point (pp) semantic metadata checks (Section 8)
"""

from datetime import date
from decimal import Decimal

import pytest

from app.calculate import Step, _step_label
from app.calculation_engine.parser import parse
from app.models import Fact
from app.question_parser.expression import ExprNode, LeafRef
from app.question_parser.llm import LLMParser
from app.question_parser.rules import Catalog, Parsed, RuleParser
from app.resolution import resolve
from app.seed import REPORT
from app.verification.checks import verify
from app.verification.question import question_check


def _fact(
    fid: str,
    metric: str,
    period: str,
    value: Decimal,
    *,
    statement: str = "income",
    metric_raw: str | None = None,
    currency: str = "USD",
    scale: int = 1000000,
    company: str = "Synth Corp",
    scope: str = "consolidated",
    box: list[float] | None = None,
) -> Fact:
    return Fact(
        fact_id=fid,
        document_id="doc-hardening",
        company=company,
        metric_raw=metric_raw or metric.replace("_", " "),
        metric_normalized=metric,
        period=period,
        period_type="annual",
        period_end_date=date(int(period[2:]), 9, 30),
        value=value,
        raw_text=str(value),
        scale=scale,
        currency=currency,
        fact_type="monetary",
        statement=statement,
        section="Statements",
        scope=scope,
        reporting_basis="US GAAP",
        restated=False,
        pdf_page_index=0,
        printed_page_number=1,
        bbox=box or [0.0, 0.0, 10.0, 10.0],
        extraction_method="synthetic",
        extraction_confidence=1.0,
    )


def _synth_corpus() -> list[Fact]:
    return [
        _fact("GP26", "gross_profit", "FY2026", Decimal(60)),
        _fact("GP25", "gross_profit", "FY2025", Decimal(50)),
        _fact("REV26", "revenue", "FY2026", Decimal(120)),
        _fact("REV25", "revenue", "FY2025", Decimal(110)),
        _fact("REV24", "revenue", "FY2024", Decimal(100)),
        _fact("NI26", "net_income", "FY2026", Decimal(24)),
        _fact("RD26", "research_and_development", "FY2026", Decimal(12)),
        _fact("SGA26", "selling_general_administrative", "FY2026", Decimal(18)),
        _fact("CD26", "current_debt", "FY2026", Decimal(10), statement="balance"),
        _fact("NCD26", "noncurrent_debt", "FY2026", Decimal(40), statement="balance"),
        _fact("CP26", "commercial_paper", "FY2026", Decimal(5), statement="balance"),
        _fact("CASH26", "cash", "FY2026", Decimal(20), statement="balance"),
        _fact(
            "MKT26", "current_securities", "FY2026", Decimal(10), statement="balance"
        ),
        _fact("REC26", "receivables", "FY2026", Decimal(15), statement="balance"),
        _fact("INV26", "inventory", "FY2026", Decimal(25), statement="balance"),
        _fact("PREP26", "prepaid_expenses", "FY2026", Decimal(6), statement="balance"),
        _fact("CA26", "current_assets", "FY2026", Decimal(76), statement="balance"),
        _fact(
            "CL26", "current_liabilities", "FY2026", Decimal(50), statement="balance"
        ),
        _fact("TL26", "total_liabilities", "FY2026", Decimal(100), statement="balance"),
        _fact("EQ26", "equity", "FY2026", Decimal(80), statement="balance"),
        _fact(
            "OCF26", "operating_cash_flow", "FY2026", Decimal(45), statement="cash_flow"
        ),
        _fact("CAP26", "capex", "FY2026", Decimal(-10), statement="cash_flow"),
    ]


# --- 1. Section 3: All 12 Adversarial Mocked-LLM Semantic Verification Attacks ---


@pytest.mark.parametrize(
    ("attack_name", "question", "ids", "formula", "bad_parsed"),
    [
        (
            "1_wrong_operation_for_metrics",
            "What were R&D and SG&A expenses relative to revenue in FY2026?",
            ("RD26", "SGA26", "REV26"),
            "subtract(add(RD26,SGA26),REV26)",
            Parsed(
                intent="calculation",
                metrics=[
                    "research_and_development",
                    "selling_general_administrative",
                    "revenue",
                ],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="opex_share_of_revenue",
                expression=ExprNode(
                    op="subtract",
                    args=[
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(
                                    metric="research_and_development", period="FY2026"
                                ),
                                LeafRef(
                                    metric="selling_general_administrative",
                                    period="FY2026",
                                ),
                            ],
                        ),
                        LeafRef(metric="revenue", period="FY2026"),
                    ],
                ),
            ),
        ),
        (
            "2_reversed_operands",
            "What was the debt-to-equity ratio in FY2026?",
            ("EQ26", "CD26", "NCD26", "CP26"),
            "ratio(EQ26,add(add(CD26,NCD26),CP26))",
            Parsed(
                intent="calculation",
                metrics=[
                    "equity",
                    "current_debt",
                    "noncurrent_debt",
                    "commercial_paper",
                ],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="debt_to_equity",
                expression=ExprNode(
                    op="ratio",
                    args=[
                        LeafRef(metric="equity", period="FY2026"),
                        ExprNode(
                            op="add",
                            args=[
                                ExprNode(
                                    op="add",
                                    args=[
                                        LeafRef(metric="current_debt", period="FY2026"),
                                        LeafRef(
                                            metric="noncurrent_debt", period="FY2026"
                                        ),
                                    ],
                                ),
                                LeafRef(metric="commercial_paper", period="FY2026"),
                            ],
                        ),
                    ],
                ),
            ),
        ),
        (
            "3_incorrect_expression_grouping",
            "What were R&D plus SG&A expenses relative to revenue in FY2026?",
            ("RD26", "SGA26", "REV26"),
            "margin(RD26,add(SGA26,REV26))",
            Parsed(
                intent="calculation",
                metrics=[
                    "research_and_development",
                    "selling_general_administrative",
                    "revenue",
                ],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="opex_share_of_revenue",
                expression=ExprNode(
                    op="margin",
                    args=[
                        LeafRef(metric="research_and_development", period="FY2026"),
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(
                                    metric="selling_general_administrative",
                                    period="FY2026",
                                ),
                                LeafRef(metric="revenue", period="FY2026"),
                            ],
                        ),
                    ],
                ),
            ),
        ),
        (
            "4_different_financial_question",
            "What was the quick ratio in FY2026?",
            ("CA26", "CL26"),
            "subtract(CA26,CL26)",
            Parsed(
                intent="calculation",
                metrics=["current_assets", "current_liabilities"],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="quick_ratio",
                expression=ExprNode(
                    op="subtract",
                    args=[
                        LeafRef(metric="current_assets", period="FY2026"),
                        LeafRef(metric="current_liabilities", period="FY2026"),
                    ],
                ),
            ),
        ),
        (
            "5_extra_unrequested_operands",
            "What were combined R&D and SG&A expenses in FY2026?",
            ("RD26", "SGA26", "NI26"),
            "add(add(RD26,SGA26),NI26)",
            Parsed(
                intent="calculation",
                metrics=[
                    "research_and_development",
                    "selling_general_administrative",
                    "net_income",
                ],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="combined_opex",
                expression=ExprNode(
                    op="add",
                    args=[
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(
                                    metric="research_and_development", period="FY2026"
                                ),
                                LeafRef(
                                    metric="selling_general_administrative",
                                    period="FY2026",
                                ),
                            ],
                        ),
                        LeafRef(metric="net_income", period="FY2026"),
                    ],
                ),
            ),
        ),
        (
            "6_missing_required_operand_cp_in_net_debt",
            "What was net debt in FY2026?",
            ("CD26", "NCD26", "CASH26"),
            "subtract(add(CD26,NCD26),CASH26)",
            Parsed(
                intent="calculation",
                metrics=["current_debt", "noncurrent_debt", "cash"],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="net_debt",
                expression=ExprNode(
                    op="subtract",
                    args=[
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(metric="current_debt", period="FY2026"),
                                LeafRef(metric="noncurrent_debt", period="FY2026"),
                            ],
                        ),
                        LeafRef(metric="cash", period="FY2026"),
                    ],
                ),
            ),
        ),
        (
            "7_percent_change_instead_of_pp",
            "What was the gross margin change between FY2025 and FY2026?",
            ("GP26", "GP25"),
            "percent_change(GP26,GP25)",
            Parsed(
                intent="calculation",
                metrics=["gross_profit"],
                periods=["FY2026", "FY2025"],
                operation="percent_change",
                entity=None,
                needs_clarification=False,
                reason=None,
            ),
        ),
        (
            "8_incorrect_denominator",
            "What were R&D plus SG&A expenses as a percentage of revenue in FY2026?",
            ("RD26", "SGA26", "GP26"),
            "margin(add(RD26,SGA26),GP26)",
            Parsed(
                intent="calculation",
                metrics=[
                    "research_and_development",
                    "selling_general_administrative",
                    "gross_profit",
                ],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="opex_share_of_revenue",
                expression=ExprNode(
                    op="margin",
                    args=[
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(
                                    metric="research_and_development", period="FY2026"
                                ),
                                LeafRef(
                                    metric="selling_general_administrative",
                                    period="FY2026",
                                ),
                            ],
                        ),
                        LeafRef(metric="gross_profit", period="FY2026"),
                    ],
                ),
            ),
        ),
        (
            "9_unsupported_formula_family_ebitda",
            "What was EBITDA in FY2026?",
            ("NI26", "CAP26"),
            "add(NI26,CAP26)",
            Parsed(
                intent="calculation",
                metrics=["net_income", "capex"],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="ebitda",
                expression=ExprNode(
                    op="add",
                    args=[
                        LeafRef(metric="net_income", period="FY2026"),
                        LeafRef(metric="capex", period="FY2026"),
                    ],
                ),
            ),
        ),
        (
            "10_misleading_declared_family",
            "What was working capital in FY2026?",
            ("CD26", "CASH26"),
            "subtract(CD26,CASH26)",
            Parsed(
                intent="calculation",
                metrics=["current_debt", "cash"],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="working_capital",
                expression=ExprNode(
                    op="subtract",
                    args=[
                        LeafRef(metric="current_debt", period="FY2026"),
                        LeafRef(metric="cash", period="FY2026"),
                    ],
                ),
            ),
        ),
        (
            "11_ignored_exclusion_qualifier",
            "What was working capital excluding prepaid expenses in FY2026?",
            ("CA26", "CL26"),
            "subtract(CA26,CL26)",
            Parsed(
                intent="calculation",
                metrics=["current_assets", "current_liabilities"],
                periods=["FY2026"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="working_capital",
                expression=ExprNode(
                    op="subtract",
                    args=[
                        LeafRef(metric="current_assets", period="FY2026"),
                        LeafRef(metric="current_liabilities", period="FY2026"),
                    ],
                ),
            ),
        ),
        (
            "12_valid_nested_ast_unrelated_to_question",
            "What was return on equity in FY2026?",
            ("GP26", "REV26", "GP25", "REV25"),
            "subtract(margin(GP26,REV26),margin(GP25,REV25))",
            Parsed(
                intent="calculation",
                metrics=["gross_profit", "revenue"],
                periods=["FY2026", "FY2025"],
                operation="multi_hop",
                entity=None,
                needs_clarification=False,
                reason=None,
                family="margin_change",
                expression=ExprNode(
                    op="subtract",
                    args=[
                        ExprNode(
                            op="margin",
                            args=[
                                LeafRef(metric="gross_profit", period="FY2026"),
                                LeafRef(metric="revenue", period="FY2026"),
                            ],
                        ),
                        ExprNode(
                            op="margin",
                            args=[
                                LeafRef(metric="gross_profit", period="FY2025"),
                                LeafRef(metric="revenue", period="FY2025"),
                            ],
                        ),
                    ],
                ),
            ),
        ),
    ],
)
def test_adversarial_llm_proposals_fail_closed(
    monkeypatch, attack_name, question, ids, formula, bad_parsed
):
    rows = _synth_corpus()
    cat = Catalog(
        tuple(sorted({r.metric_normalized for r in rows if r.metric_normalized})),
        ("FY2026", "FY2025", "FY2024"),
    )

    # 1. LLMParser._parse must refuse invalid overrides or mismatched plans
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "gpt-test")
    monkeypatch.setenv("LLM_API_KEY", "fake-key")
    parser = LLMParser()
    monkeypatch.setattr(
        parser, "_request", lambda *a, **k: bad_parsed.model_dump_json()
    )
    reconciled = parser.parse(question, cat)
    # Either LLMParser rejects and falls back to rules, or downstream resolve/question_check fails closed
    if (
        parser.trace["parser"] == "llm"
        and reconciled.operation == "multi_hop"
        and reconciled.expression is not None
    ):
        plan = resolve(question, reconciled, rows, "Synth Corp")
        if plan.formula:
            chk = question_check(question, "Synth Corp", rows, plan.ids, plan.formula)
            assert not chk.passed, f"{attack_name} unexpectedly passed parser+check!"

    # 2. Independent question_check must ALWAYS reject the adversarial formula directly
    direct_chk = question_check(question, "Synth Corp", rows, ids, formula)
    assert not direct_chk.passed, f"{attack_name} bypassed question_check!"


def test_legitimate_llm_paraphrase_opex_share_verified():
    rows = _synth_corpus()
    # "What were total borrowings in FY2026?" yields RuleParser "No matching metric found..."
    # so it exercises the closed-world fallback verifier end-to-end.
    q = "What were total borrowings in FY2026?"
    chk = question_check(
        q,
        "Synth Corp",
        rows,
        ("CD26", "NCD26", "CP26"),
        "add(add(CD26,NCD26),CP26)",
    )
    assert chk.passed


# --- 2. Section 4: Debt Definitions & Double-Counting ---


def test_debt_definitions_separate_cp_double_counting_and_missing():
    rows = _synth_corpus()
    cat = Catalog(tuple(sorted({r.metric_normalized for r in rows})), ("FY2026",))

    # Unqualified net debt includes commercial_paper: (10 + 40 + 5) - 20 = 35
    q_net = "What was net debt in FY2026?"
    p_net = RuleParser().parse(q_net, cat)
    plan_net = resolve(q_net, p_net, rows, "Synth Corp")
    assert plan_net.ids == ("CD26", "NCD26", "CP26", "CASH26")
    assert "commercial paper" in (plan_net.definition_note or "").lower()
    assert "excluding marketable securities" in (plan_net.definition_note or "").lower()

    # Net debt including marketable securities: (10 + 40 + 5) - (20 + 10) = 25
    q_net_mkt = "What was net debt including marketable securities in FY2026?"
    p_mkt = RuleParser().parse(q_net_mkt, cat)
    plan_mkt = resolve(q_net_mkt, p_mkt, rows, "Synth Corp")
    assert plan_mkt.ids == ("CD26", "NCD26", "CP26", "CASH26", "MKT26")

    # Explicit term debt excludes commercial_paper: (10 + 40) - 20 = 30
    q_term = "What was net term debt in FY2026?"
    p_term = RuleParser().parse(q_term, cat)
    plan_term = resolve(q_term, p_term, rows, "Synth Corp")
    assert plan_term.ids == ("CD26", "NCD26", "CASH26")

    # Consistent Debt-to-Equity includes commercial paper: (10 + 40 + 5) / 80
    q_de = "What was debt-to-equity ratio in FY2026?"
    p_de = RuleParser().parse(q_de, cat)
    plan_de = resolve(q_de, p_de, rows, "Synth Corp")
    assert plan_de.ids == ("CD26", "NCD26", "CP26", "EQ26")

    # Double-counting guard when current_debt already says "Short-term debt and commercial paper"
    cp_in_cur = [
        _fact(
            "CD26",
            "current_debt",
            "FY2026",
            Decimal(15),
            statement="balance",
            metric_raw="Short-term debt and commercial paper",
        ),
        _fact("NCD26", "noncurrent_debt", "FY2026", Decimal(40), statement="balance"),
        _fact("CP26", "commercial_paper", "FY2026", Decimal(5), statement="balance"),
        _fact("CASH26", "cash", "FY2026", Decimal(20), statement="balance"),
    ]
    blocked_cp = resolve(q_net, p_net, cp_in_cur, "Synth Corp")
    assert (
        blocked_cp.clarification
        and "commercial paper" in blocked_cp.clarification.lower()
    )

    # total_debt + component guard
    total_plus_cp = [
        _fact("TD26", "total_debt", "FY2026", Decimal(55), statement="balance"),
        _fact("CP26", "commercial_paper", "FY2026", Decimal(5), statement="balance"),
        _fact("CASH26", "cash", "FY2026", Decimal(20), statement="balance"),
    ]
    cat_tot = Catalog(("total_debt", "commercial_paper", "cash"), ("FY2026",))
    p_tot_inc = RuleParser().parse(
        "What was net debt including commercial paper in FY2026?", cat_tot
    )
    assert (
        p_tot_inc.needs_clarification
        and "total debt" in (p_tot_inc.reason or "").lower()
    )
    assert resolve(
        "What was net debt in FY2026?", p_net, total_plus_cp, "Synth Corp"
    ).clarification

    # Missing borrowing component refuses instead of assuming 0
    missing_ncd = Catalog(("current_debt", "cash"), ("FY2026",))
    p_miss = RuleParser().parse(q_net, missing_ncd)
    assert (
        p_miss.needs_clarification and "assumed zero" in (p_miss.reason or "").lower()
    )


# --- 3. Section 5: Quick Ratio Semantics ---


def test_quick_ratio_semantics_and_prepaid_caveat():
    rows = _synth_corpus()
    # Missing current_securities -> explicit request fails closed
    no_mkt_cat = Catalog(
        (
            "cash",
            "receivables",
            "inventory",
            "current_assets",
            "prepaid_expenses",
            "current_liabilities",
        ),
        ("FY2026",),
    )
    p_req_mkt = RuleParser().parse(
        "What was quick ratio including marketable securities in FY2026?", no_mkt_cat
    )
    assert (
        p_req_mkt.needs_clarification
        and "marketable securities" in (p_req_mkt.reason or "").lower()
    )

    # Missing receivables -> refuses rather than silently falling back to CA - Inv
    no_rec_cat = Catalog(
        (
            "cash",
            "inventory",
            "current_assets",
            "prepaid_expenses",
            "current_liabilities",
        ),
        ("FY2026",),
    )
    p_no_rec = RuleParser().parse("What was the quick ratio in FY2026?", no_rec_cat)
    assert (
        p_no_rec.needs_clarification and "receivable" in (p_no_rec.reason or "").lower()
    )

    # Standard quick ratio excludes inventory AND prepaid_expenses -> (20 + 10 + 15) / 50 = 0.90
    full_cat = Catalog(tuple(sorted({r.metric_normalized for r in rows})), ("FY2026",))
    p_std = RuleParser().parse("What was the quick ratio in FY2026?", full_cat)
    plan_std = resolve("What was the quick ratio in FY2026?", p_std, rows, "Synth Corp")
    assert plan_std.ids == ("CASH26", "MKT26", "REC26", "CL26")
    assert "prepaid" not in (plan_std.definition_note or "").lower()

    # Explicit alternative "current assets minus inventory" warns about prepaid/non-quick assets
    q_alt = "What was quick ratio using current assets minus inventory in FY2026?"
    p_alt = RuleParser().parse(q_alt, full_cat)
    plan_alt = resolve(q_alt, p_alt, rows, "Synth Corp")
    assert plan_alt.formula == "ratio(subtract(CA26,INV26),CL26)"
    assert "prepaid" in (plan_alt.definition_note or "").lower()


# --- 4. Section 6 & 8: Reversed Comparison Ordering, Span Caps, INR Crore, Percentage Points ---


def test_reversed_period_comparison_and_range_cap():
    rows = _synth_corpus()
    cat = Catalog(
        tuple(sorted({r.metric_normalized for r in rows})),
        ("FY2026", "FY2025", "FY2024"),
    )

    q_fwd = "What was the change in gross margin from FY2025 to FY2026?"
    q_rev = "What was the change in gross margin from FY2026 to FY2025?"
    p_fwd = resolve(q_fwd, RuleParser().parse(q_fwd, cat), rows, "Synth Corp")
    p_rev = resolve(q_rev, RuleParser().parse(q_rev, cat), rows, "Synth Corp")
    assert p_fwd.ids == ("GP26", "REV26", "GP25", "REV25")
    assert p_rev.ids == ("GP25", "REV25", "GP26", "REV26")
    assert question_check(q_rev, "Synth Corp", rows, p_rev.ids, p_rev.formula).passed

    # Year range exceeding 5 years difference (>6 years inclusive) refuses cleanly
    cat_long = Catalog(
        ("revenue",),
        ("FY2026", "FY2025", "FY2024", "FY2023", "FY2022", "FY2021", "FY2020"),
    )
    p_span = RuleParser().parse(
        "What was total revenue from FY2020 to FY2026?", cat_long
    )
    assert (
        p_span.needs_clarification
        and "at most 6 consecutive" in (p_span.reason or "").lower()
    )

    # Missing intermediate year refuses cleanly at fact resolution
    rows_gap = [f for f in rows if f.period != "FY2025"]
    cat_gap = Catalog(("revenue",), ("FY2026", "FY2024"))
    q_gap = "What was total revenue from FY2024 to FY2026?"
    p_gap = RuleParser().parse(q_gap, cat_gap)
    plan_gap = resolve(q_gap, p_gap, rows_gap, "Synth Corp")
    assert plan_gap.clarification and "FY2025" in plan_gap.clarification


def test_inr_crore_multihop_presentation_and_pp_unit(client, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    owner = {"X-Session-Id": "hardening-inr"}
    up = client.post(
        "/documents",
        headers=owner,
        files={"file": ("apple.pdf", REPORT.read_bytes(), "application/pdf")},
        data={"company": "Apple Inc."},
    ).json()
    doc_id = up["document_id"]
    res = client.post(
        "/ask",
        headers=owner,
        json={
            "document_id": doc_id,
            "question": "What was the change in gross margin from FY2026 to FY2025?",
        },
    ).json()
    assert res["status"] == "verified"
    assert res["result"]["unit"] == "pp"
    assert res["result"]["representation"] == "percentage_points"
    assert res["result"]["semantic_kind"] == "percentage_points"
    assert "-1.88 percentage points" in res["answer"]
    assert "for FY2025 compared with FY2026" in res["answer"]
    assert res["steps"][-1]["unit"] == "pp"

    # Explicit USD conversion refusal message or INR formatting helper sanity
    from app.ask import _format_multihop_currency

    assert (
        _format_multihop_currency(
            "123456000000", "INR", [{"scale": 10000000, "fact_type": "monetary"}]
        )
        == "INR 12,345.60 crore"
    )
    assert (
        _format_multihop_currency(
            "-5000000000", "USD", [{"scale": 1000000, "fact_type": "monetary"}]
        )
        == "USD -5,000 million"
    )


# --- 5. Section 7: All 12 Intermediate-Step Metadata Tampering Checks ---


def _tamper_fixture(tmp_path):
    import pymupdf

    pdf = pymupdf.open()
    page = pdf.new_page()
    boxes = {}
    for idx, val in enumerate(["30", "20", "100"]):
        r = pymupdf.Rect(72, 70 + idx * 20, 140, 86 + idx * 20)
        page.insert_text((74, 82 + idx * 20), val)
        boxes[idx] = [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)]
    path = tmp_path / "tamper.pdf"
    pdf.save(path)
    pdf.close()
    facts = {
        "F_RD": _fact(
            "F_RD",
            "research_and_development",
            "FY2026",
            Decimal(30),
            metric_raw="R&D\";os.system('x')",
            box=boxes[0],
        ),
        "F_SGA": _fact(
            "F_SGA",
            "selling_general_administrative",
            "FY2026",
            Decimal(20),
            box=boxes[1],
        ),
        "F_REV": _fact("F_REV", "revenue", "FY2026", Decimal(100), box=boxes[2]),
    }
    valid_steps = [
        Step(
            step_id="s1",
            op="add",
            inputs=["F_RD", "F_SGA"],
            fact_ids=["F_RD", "F_SGA"],
            depends_on=[],
            label="research and development (FY2026) + selling general administrative (FY2026)",
            value="50000000",
            unit="USD",
            result_type="currency",
        ),
        Step(
            step_id="s2",
            op="margin",
            inputs=["s1", "F_REV"],
            fact_ids=["F_RD", "F_SGA", "F_REV"],
            depends_on=["s1"],
            label="S1 ÷ revenue (FY2026) × 100",
            value="50.0",
            unit="%",
            result_type="percent",
        ),
    ]
    return path, facts, valid_steps


@pytest.mark.parametrize(
    "mutation",
    [
        "step_id",
        "op",
        "inputs",
        "depends_on",
        "fact_ids",
        "value",
        "unit",
        "result_type",
        "swap_order",
        "missing_step",
        "duplicate_step",
        "fabricated_fact_key",
    ],
)
def test_intermediate_step_metadata_tampering_rejected(tmp_path, mutation):
    path, facts, base_steps = _tamper_fixture(tmp_path)
    tree = parse("margin(add(F_RD,F_SGA),F_REV)")

    # Untrusted PDF metric_raw prose sanitized out of step labels
    from app.calculation_engine.evaluator import evaluate_steps

    raw_only = _fact(
        "F_RD",
        "research_and_development",
        "FY2026",
        Decimal(30),
        metric_raw='R&D";os.system("x")',
    )
    raw_only.metric_normalized = None
    eval_steps = evaluate_steps(parse("add(F_RD,F_SGA)"), {**facts, "F_RD": raw_only})
    assert isinstance(eval_steps, list)
    safe_label = _step_label(eval_steps[0], {**facts, "F_RD": raw_only}, {})
    assert ";" not in safe_label and "os.system" not in safe_label

    # Baseline valid steps must pass cleanly
    baseline = verify(tree, facts, path, Decimal(50), expected_steps=base_steps)
    assert all(c.passed for c in baseline)

    tampered = [s.model_copy(deep=True) for s in base_steps]
    if mutation == "step_id":
        tampered[0].step_id = "s99"
    elif mutation == "op":
        tampered[0].op = "subtract"
    elif mutation == "inputs":
        tampered[0].inputs = ["F_SGA", "F_RD"]
    elif mutation == "depends_on":
        tampered[1].depends_on = []
    elif mutation == "fact_ids":
        tampered[1].fact_ids = ["F_RD", "F_REV"]
    elif mutation == "value":
        tampered[0].value = "51000000"
    elif mutation == "unit":
        tampered[1].unit = "pp"
    elif mutation == "result_type":
        tampered[0].result_type = "ratio"
    elif mutation == "swap_order":
        tampered = [tampered[1], tampered[0]]
    elif mutation == "missing_step":
        tampered = [tampered[0]]
    elif mutation == "duplicate_step":
        tampered = [tampered[0], tampered[0], tampered[1]]
    elif mutation == "fabricated_fact_key":
        tampered[0].fact_ids = ["F_RD", "F_FAKE"]

    bad_checks = verify(tree, facts, path, Decimal(50), expected_steps=tampered)
    assert not all(c.passed for c in bad_checks), f"Mutation {mutation} was not caught!"
    assert any(c.name == "recomputation" and not c.passed for c in bad_checks)


def test_component_completeness_and_grouped_formula_wording():
    rows = _synth_corpus()
    cat = Catalog(tuple(sorted({r.metric_normalized for r in rows})), ("FY2026",))
    q_mkt = "What was net debt including marketable securities in FY2026?"
    p_mkt = RuleParser().parse(q_mkt, cat)
    assert "− (cash and cash equivalents + current marketable securities)" in (
        p_mkt.definition_note or ""
    )

    # Absent commercial_paper -> clearly qualified as extracted term-debt subtotal
    no_cp_cat = Catalog(("current_debt", "noncurrent_debt", "cash"), ("FY2026",))
    p_sub = RuleParser().parse("What was net debt in FY2026?", no_cp_cat)
    assert "subtotal" in (p_sub.definition_note or "").lower()

    # Unmapped borrowing line on balance sheet -> cannot silently omit as zero
    unmapped_debt = _fact(
        "UMB26",
        "current_debt",
        "FY2026",
        Decimal(12),
        statement="balance",
        metric_raw="Short-term borrowings and notes payable",
    )
    unmapped_debt.metric_normalized = None
    no_cp_rows = [r for r in rows if r.metric_normalized != "commercial_paper"] + [
        unmapped_debt
    ]
    blocked_debt = resolve(
        "What was net debt in FY2026?", p_sub, no_cp_rows, "Synth Corp"
    )
    assert (
        blocked_debt.clarification
        and "unmapped borrowing item" in blocked_debt.clarification.lower()
    )

    # Unmapped liquid securities line on balance sheet -> cannot silently omit from quick ratio
    unmapped_sec = _fact(
        "UMS26",
        "current_securities",
        "FY2026",
        Decimal(9),
        statement="balance",
        metric_raw="Short-term investments",
    )
    unmapped_sec.metric_normalized = None
    no_mkt_cat = Catalog(("cash", "receivables", "current_liabilities"), ("FY2026",))
    p_qr = RuleParser().parse("What was the quick ratio in FY2026?", no_mkt_cat)
    assert "subtotal" in (p_qr.definition_note or "").lower()
    no_mkt_rows = [r for r in rows if r.metric_normalized != "current_securities"] + [
        unmapped_sec
    ]
    blocked_qr = resolve(
        "What was the quick ratio in FY2026?", p_qr, no_mkt_rows, "Synth Corp"
    )
    assert (
        blocked_qr.clarification
        and "unmapped liquid securities line" in blocked_qr.clarification.lower()
    )
