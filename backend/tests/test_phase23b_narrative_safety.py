from types import SimpleNamespace

import pymupdf

from app.narrative import (
    NarrativeClaim,
    _is_relevant_narrative,
    _pick_grounded_excerpt,
    classify_answer_type,
    is_explicit_narrative_request,
    requests_narrative,
    verify_narrative_claims,
)


def _item(*, subsection_title, evidence_type="mda_narrative"):
    return SimpleNamespace(
        evidence_type=evidence_type,
        subsection_title=subsection_title,
        note_title=None,
        text="",
        qualifiers={},
    )


def test_narrative_causal_answer_rejects_verbatim_but_off_topic_excerpt():
    question = "As of FY2023Q1, why did PepsiCo raise full year guidance for FY2023?"
    unrelated = _item(subsection_title="Foreign exchange translation")
    quote = "Foreign currency translation reflected movements in exchange rates."

    assert not _is_relevant_narrative(unrelated, quote, question, question)


def test_narrative_causal_answer_accepts_topic_matched_guidance_excerpt():
    question = "As of FY2023Q1, why did PepsiCo raise full year guidance for FY2023?"
    relevant = _item(subsection_title="Full-Year Guidance")
    quote = (
        "Given our strong start to the year, we now expect full-year 2023 "
        "organic revenue to increase 8 percent."
    )

    assert _is_relevant_narrative(relevant, quote, question, question)


def _claim(*, document_id="doc-1", company="PepsiCo", bbox):
    quote = "Given our strong start to the year."
    return NarrativeClaim(
        claim_id="claim-1",
        document_id=document_id,
        company=company,
        claim_type="management_attribution",
        text=quote,
        quote=quote,
        source_section="mda",
        disclosure_id="disclosure-1",
        pdf_page_index=0,
        bbox=bbox,
        verified=False,
    )


def test_narrative_source_verification_rejects_wrong_document_or_company(tmp_path):
    quote = "Given our strong start to the year."
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), quote)
    bbox = list(page.search_for(quote)[0])
    path = tmp_path / "narrative.pdf"
    pdf.save(path)
    pdf.close()

    document = SimpleNamespace(document_id="doc-1", company="PepsiCo")
    wrong_document = verify_narrative_claims(
        [_claim(document_id="doc-2", bbox=bbox)], document, path
    )
    wrong_company = verify_narrative_claims(
        [_claim(company="Frito-Lay", bbox=bbox)], document, path
    )
    matching = verify_narrative_claims([_claim(bbox=bbox)], document, path)

    assert not wrong_document[0].verified
    assert not wrong_company[0].verified
    assert matching[0].verified


def test_revenue_recognition_policy_questions_route_to_narrative():
    for question in (
        "When does Apple recognize revenue from product sales?",
        "What is Apple's revenue recognition policy?",
    ):
        assert is_explicit_narrative_request(question)
        assert requests_narrative(question)
        assert classify_answer_type(question) == "narrative"


def test_revenue_recognition_narrative_requires_matching_policy_topic():
    question = "What is Apple's revenue recognition policy?"
    quote = (
        "We recognize revenue when control of the promised goods or services "
        "is transferred to the customer."
    )
    policy = _item(
        subsection_title="Revenue Recognition", evidence_type="policy_narrative"
    )
    unrelated = _item(subsection_title="Legal Proceedings")
    unrelated_quote = (
        "The company is defending litigation involving revenue recognition disputes "
        "with customers."
    )
    assert _is_relevant_narrative(policy, quote, question, question)
    assert not _is_relevant_narrative(unrelated, unrelated_quote, question, question)


def test_product_sales_policy_question_accepts_goods_or_services_policy_excerpt():
    question = "When does Apple recognize revenue from product sales?"
    quote = (
        "The Company recognizes revenue when control of the promised goods or "
        "services is transferred to the customer."
    )
    policy = _item(
        subsection_title="Revenue Recognition", evidence_type="policy_narrative"
    )
    assert _is_relevant_narrative(policy, quote, question, question)


def test_legal_topic_guard_uses_item_section_and_regulatory_qualifiers():
    question = (
        "What did Zenith Corp disclose under Item 3 Legal Proceedings "
        "and what exceptions or qualifiers apply?"
    )
    quote = (
        "Under Item 3 and Rule 10b-5, Zenith Corp is subject to regulatory "
        "inquiries regarding legacy billing controls, except that all civil "
        "claims covered by insurance are excluded unless final judgment "
        "exceeds $100 million."
    )
    item = _item(subsection_title=None, evidence_type="legal_regulatory_narrative")
    item.qualifiers = {
        "section_id": "Item 3. Legal Proceedings",
        "legal_qualifiers": ["insurance exclusion", "final judgment threshold"],
    }

    assert _is_relevant_narrative(item, quote, question, question)


def test_recognition_timing_selects_rule_instead_of_amount():
    item = _item(
        subsection_title="Revenue",
        evidence_type="footnote_narrative",
    )
    item.text = (
        "The entity recognises revenue based on the amount billed for goods. "
        "Revenue from goods sold is recognised when the customer obtains control. "
        "Service revenue is recognised over time as services are delivered."
    )
    for question in (
        "When does the entity recognise revenue from goods?",
        "When is revenue from products recognized?",
    ):
        assert classify_answer_type(question) == "narrative"
        quote, _ = _pick_grounded_excerpt(item, question)
        assert "customer obtains control" in quote
        assert _is_relevant_narrative(item, quote, question, question)


def test_recognition_timing_rejects_measurement_only_and_wrong_scope():
    item = _item(
        subsection_title="Revenue Recognition",
        evidence_type="footnote_narrative",
    )
    question = "When is revenue from product sales recognized?"
    for quote in (
        "The entity recognizes revenue based on the gross amount billed for products.",
        "Revenue from services is recognized over time as services are delivered.",
        "Litigation regarding revenue recognition remains pending in court.",
    ):
        assert not _is_relevant_narrative(item, quote, question, question)


def test_recognition_active_and_passive_forms_in_policy_evidence():
    item = _item(
        subsection_title="Revenue",
        evidence_type="footnote_narrative",
    )
    question = "What is the revenue recognition policy?"
    for quote in (
        "The company recognizes revenue when control of goods transfers.",
        "The entity recognises revenue upon delivery of goods.",
        "Revenue allocated to hardware is recognized when control transfers.",
    ):
        assert _is_relevant_narrative(item, quote, question, question)


def test_recognition_policy_does_not_join_unrelated_claims():
    item = _item(
        subsection_title="Revenue",
        evidence_type="footnote_narrative",
    )
    question = "When is revenue from products recognized?"
    quote = (
        "The entity recognizes service revenue based on the amount billed. "
        "Products are shipped when the warehouse has stock."
    )
    assert not _is_relevant_narrative(item, quote, question, question)


def test_recognition_measurement_question_selects_measurement_rule():
    item = _item(
        subsection_title="Revenue",
        evidence_type="footnote_narrative",
    )
    item.text = (
        "The company recognizes revenue when control of goods transfers. "
        "The company recognizes revenue based on the consideration it expects."
    )
    question = "On what basis does the company recognize revenue?"
    quote, _ = _pick_grounded_excerpt(item, question)
    assert "consideration it expects" in quote
    assert _is_relevant_narrative(item, quote, question, question)


def test_causal_claim_must_be_relevant_even_if_indexed_as_regulatory():
    question = "Why did research and development expenses increase in FY2025?"
    quote = (
        "We plan to continue investing in future research and development activities."
    )
    for evidence_type in ("legal_regulatory_narrative", "restatement_narrative"):
        item = _item(
            subsection_title="Product and service development",
            evidence_type=evidence_type,
        )
        assert not _is_relevant_narrative(item, quote, question, question)


def test_real_microsoft_rd_table_and_management_explanation(client, monkeypatch):
    from decimal import Decimal
    from pathlib import Path

    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.setenv("ENABLE_DENSE_RETRIEVAL", "false")
    monkeypatch.setenv("ENABLE_RERANKING", "false")
    path = Path(__file__).resolve().parents[2] / "datasets/reports/microsoft-2025.pdf"
    headers = {"X-Session-Id": "msft-combined-evidence"}
    upload = client.post(
        "/documents",
        headers=headers,
        files={"file": (path.name, path.read_bytes(), "application/pdf")},
        data={"company": "Microsoft Corporation"},
    )
    assert upload.status_code == 202
    did = upload.json()["document_id"]
    result = client.post(
        "/ask",
        headers=headers,
        json={
            "document_id": did,
            "question": "What was the change in research and development expenses between FY2024 and FY2025, and what reasons did management provide?",
        },
    )
    assert result.status_code == 200
    answer = result.json()
    assert answer["status"] == "verified"
    assert Decimal(answer["result"]["value"]) == Decimal(2978000000)
    assert answer["result"]["unit"] == "USD"
    assert {
        o["period"]: Decimal(o["value"]) * o["scale"] for o in answer["operands"]
    } == {
        "FY2024": Decimal(29510000000),
        "FY2025": Decimal(32488000000),
    }
    assert len(answer["citations"]) == 2
    assert all(
        c["pdf_page_index"] == 52 and len(c["bbox"]) == 4 for c in answer["citations"]
    )
    assert answer["narrative_status"] == "supported"
    claims = answer["narrative_claims"]
    assert len(claims) == 1
    assert claims[0]["verified"] is True
    assert claims[0]["claim_type"] == "management_attribution"
    assert claims[0]["document_id"] == did
    assert claims[0]["pdf_page_index"] == 42
    assert "investments in cloud and AI engineering" in claims[0]["quote"]
    assert "Activision Blizzard acquisition" in claims[0]["quote"]
    assert len(claims[0]["bbox"]) == 4

    # Independently inspect the cited source cells and statement text, not only
    # the API's own verification flags.
    with pymupdf.open(path) as pdf:
        cells = [
            pdf[c["pdf_page_index"]].get_textbox(pymupdf.Rect(c["bbox"]))
            for c in answer["citations"]
        ]
        assert {cell.strip().replace(",", "") for cell in cells} == {"32488", "29510"}
        text = " ".join(pdf[42].get_textbox(pymupdf.Rect(claims[0]["bbox"])).split())
        assert claims[0]["quote"] in text


# --- Phase 2 P0 narrative grounding safety regressions ---


def _period_item(*, subsection_title="Results of Operations", period=None):
    return SimpleNamespace(
        evidence_type="mda_narrative",
        subsection_title=subsection_title,
        note_title=None,
        text="",
        qualifiers={},
        period=period,
    )


def test_p0a_rejects_wrong_single_year_and_wrong_year_causal_sentence():
    question = "Why did revenue increase in FY2025?"
    item = _period_item(subsection_title="Revenue")
    # Wrong single year
    assert not _is_relevant_narrative(
        item,
        "In FY2022, revenue increased primarily due to cloud growth.",
        question,
        question,
    )
    # Wrong-year causal clause followed by requested year in an unrelated sentence
    assert not _is_relevant_narrative(
        item,
        "In FY2022, revenue increased primarily due to cloud growth. The company will hold its annual meeting in 2025.",
        question,
        question,
    )
    # Wrong period metadata when quote has no explicit year
    assert not _is_relevant_narrative(
        _period_item(subsection_title="Revenue", period="FY2022"),
        "Revenue increased primarily due to cloud growth.",
        question,
        question,
    )


def test_p0a_accepts_valid_comparisons_metadata_and_fy_notations():
    item = _period_item(subsection_title="Revenue")
    # Valid current-year vs prior-year comparison
    assert _is_relevant_narrative(
        item,
        "Revenue increased in FY2025 compared with FY2024 primarily due to cloud growth.",
        "Why did revenue increase in FY2025?",
        "Why did revenue increase in FY2025?",
    )
    # Valid causal explanation without explicit year but with matching period metadata
    assert _is_relevant_narrative(
        _period_item(subsection_title="Revenue", period="FY2025"),
        "Revenue increased primarily due to cloud growth.",
        "Why did revenue increase in FY2025?",
        "Why did revenue increase in FY2025?",
    )
    # Fiscal year notation variations
    for question, quote in (
        (
            "Why did revenue increase in FY25?",
            "Revenue increased in fiscal year 2025 primarily due to cloud growth.",
        ),
        (
            "Why did revenue increase in fiscal 2025?",
            "In FY 2025, revenue increased primarily due to cloud growth.",
        ),
    ):
        assert _is_relevant_narrative(item, quote, question, question)


def test_p0b_rejects_future_plan_with_historical_word_and_accepts_separate_outlook():
    question = "Why did research and development expenses increase in FY2025?"
    item = _period_item(subsection_title="Research and Development")
    # Future-looking single sentence containing both causal cue and historical verb/year
    assert not _is_relevant_narrative(
        item,
        "We plan to continue investing in AI due to demand that grew during 2025.",
        question,
        question,
    )
    # Pure historical attribution
    assert _is_relevant_narrative(
        item,
        "Research and development expenses increased in FY2025 due to higher cloud engineering costs.",
        question,
        question,
    )
    # Valid historical attribution followed by a separate future outlook sentence
    assert _is_relevant_narrative(
        item,
        "Research and development expenses increased in FY2025 due to higher cloud engineering costs. We expect to continue investing in AI in FY2026.",
        question,
        question,
    )


def test_p0c_context_sensitive_reflects_causal_wording():
    question = "Why did research and development expenses increase in FY2025?"
    item = _period_item(subsection_title="Research and Development")
    # Descriptive business-objective statement (must reject)
    assert not _is_relevant_narrative(
        item,
        "Research and development expenses for FY2025 reflect our ongoing commitment to innovation.",
        question,
        question,
    )
    # Valid change attribution using reflects/reflecting (must accept)
    assert _is_relevant_narrative(
        item,
        "The increase in research and development expenses reflects higher personnel costs.",
        question,
        question,
    )
    assert _is_relevant_narrative(
        item,
        "Research and development expenses increased in FY2025, reflecting higher AI engineering costs.",
        question,
        question,
    )


def test_p0d_topic_guard_blocks_sga_for_rd_question_in_helper_and_builder():
    question = "Why did research and development expenses increase in FY2025?"
    sga_item = SimpleNamespace(
        disclosure_id="d-sga",
        document_id="doc-1",
        evidence_type="mda_narrative",
        source_section="mda",
        note_number=None,
        note_title=None,
        subsection_title="SG&A",
        row_label=None,
        col_label=None,
        metric_key=None,
        table_caption=None,
        raw_text=None,
        text="Selling, general and administrative expenses increased primarily due to higher headcount.",
        period="FY2025",
        pdf_page_index=0,
        printed_page_number=1,
        bbox=[10, 10, 500, 50],
        qualifiers={},
    )
    assert not _is_relevant_narrative(sga_item, sga_item.text, question, question)


# --- Phase 3 adversarial direction and material qualifier regressions ---


def test_p3c_rejects_contradictory_direction_and_preserves_valid_attributions():
    inc_q = "Why did research and development expenses increase in FY2025?"
    dec_q = "Why did research and development expenses decrease in FY2025?"
    item = _period_item(subsection_title="Research and Development", period="FY2025")

    # Contradictory directions must reject
    assert not _is_relevant_narrative(
        item,
        "Research and development expenses decreased in FY2025 due to lower staffing costs.",
        inc_q,
        inc_q,
    )
    assert not _is_relevant_narrative(
        item,
        "Research and development expenses increased in FY2025 due to higher staffing costs.",
        dec_q,
        dec_q,
    )
    # Matching directions, negation, non-driver, and offsetting factors must remain accepted
    assert _is_relevant_narrative(
        item,
        "Research and development expenses increased in FY2025 due to higher staffing costs.",
        inc_q,
        inc_q,
    )
    assert _is_relevant_narrative(
        item,
        "Research and development expenses decreased in FY2025 due to lower staffing costs.",
        dec_q,
        dec_q,
    )
    assert _is_relevant_narrative(
        item,
        "Research and development expenses increased in FY2025, which was not due to staffing costs.",
        inc_q,
        inc_q,
    )
    assert _is_relevant_narrative(
        item,
        "Research and development expenses changed in FY2025 due to several factors, none of which were significant.",
        inc_q,
        inc_q,
    )
    assert _is_relevant_narrative(
        item,
        "Research and development expenses increased in FY2025 due to higher AI costs, partially offset by lower contractor expenses.",
        inc_q,
        inc_q,
    )


def test_p3d_build_narrative_response_refuses_dropped_material_qualifier(
    tmp_path, monkeypatch
):
    from app.narrative import build_narrative_response

    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.setenv("ENABLE_DENSE_RETRIEVAL", "false")
    text = (
        "Research and development expenses increased in FY2025 primarily due to "
        "higher AI cloud engineering costs and additional hiring across core product teams. "
        "We also continued supporting legacy enterprise platforms during the transition period. "
        "However, this increase was partially offset by lower contractor expenses and the "
        "divestiture of a smaller unit."
    )
    pdf_path = tmp_path / "qualifier.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 400), text)
        pdf.save(pdf_path)

    doc = SimpleNamespace(document_id="doc-1", company="Acme Corp")
    item = SimpleNamespace(
        disclosure_id="d-qual",
        document_id="doc-1",
        evidence_type="mda_narrative",
        source_section="mda",
        note_number=None,
        note_title=None,
        subsection_title="Research and Development",
        row_label=None,
        col_label=None,
        metric_key=None,
        table_caption=None,
        raw_text=None,
        text=text,
        period="FY2025",
        pdf_page_index=0,
        printed_page_number=1,
        bbox=[50, 50, 550, 400],
        qualifiers={},
    )
    bundle = build_narrative_response(
        "Why did research and development expenses increase in FY2025?",
        doc,
        [item],
        pdf_path,
    )
    assert bundle.narrative_status == "unavailable"
    assert bundle.narrative_claims == []

