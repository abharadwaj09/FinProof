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
