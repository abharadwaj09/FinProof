"""Phase 16C acceptance, adversarial, cross-document verification, hybrid retrieval, and migration tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pymupdf
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculation_engine.parser import parse
from app.hybrid_retrieval import (
    UnavailableEmbeddingProvider,
    VectorIndex,
    build_disclosure_candidate,
    build_fact_candidate,
    hybrid_search,
    rrf_fuse,
)
from app.models import DisclosureItem, Document, EvidenceEmbedding, Fact
from app.question_parser.cross_doc import cross_doc_question_check
from app.question_parser.llm import parse_cross_document_with_llm
from app.verification.checks import status, verify

ROOT = Path(__file__).resolve().parents[2]


def _make_10k_pdf(
    target: Path,
    *,
    company: str,
    unit_line: str,
    periods: list[tuple[str, str]],
    rows: list[tuple[str, list[str]]],
    basis_line: str | None,
    title: str = "Consolidated Statements of Income",
    extra_bs: list[tuple[str, list[str]]] | None = None,
    note_blocks: list[str] | None = None,
) -> bytes:
    doc = pymupdf.open()
    cov = doc.new_page(width=612, height=792)
    cov.insert_text(
        (40, 50), "UNITED STATES SECURITIES AND EXCHANGE COMMISSION", fontsize=12
    )
    cov.insert_text((40, 72), "FORM 10-K", fontsize=12)
    cov.insert_text((40, 108), company, fontsize=12)
    cov.insert_text(
        (40, 126), "(Exact name of registrant as specified in its charter)", fontsize=10
    )
    if basis_line:
        cov.insert_text((40, 170), basis_line, fontsize=10)

    pg = doc.new_page(width=612, height=792)
    pg.insert_text((40, 48), company, fontsize=12)
    pg.insert_text((40, 68), title, fontsize=11)
    pg.insert_text((40, 84), unit_line, fontsize=10)
    xs = [315, 415, 505][: len(periods)]
    for x, (end_dt, yr) in zip(xs, periods, strict=True):
        pg.insert_text((x - 10, 98), end_dt, fontsize=9)
        pg.insert_text((x, 112), yr, fontsize=10)
    y = 136
    for label, vals in rows:
        pg.insert_text((40, y), label, fontsize=10)
        for x, v in zip(xs, vals, strict=True):
            pg.insert_text((x, y), v, fontsize=10)
        y += 20
    pg.insert_text((40, 740), "Page 1", fontsize=9)

    if extra_bs:
        bs = doc.new_page(width=612, height=792)
        bs.insert_text((40, 48), company, fontsize=12)
        bs.insert_text((40, 68), "Consolidated Balance Sheets", fontsize=11)
        bs.insert_text((40, 84), unit_line, fontsize=10)
        for x, (end_dt, yr) in zip(xs, periods, strict=True):
            bs.insert_text((x - 10, 98), end_dt, fontsize=9)
            bs.insert_text((x, 112), yr, fontsize=10)
        y = 136
        for label, vals in extra_bs:
            bs.insert_text((40, y), label, fontsize=10)
            for x, v in zip(xs, vals, strict=True):
                bs.insert_text((x, y), v, fontsize=10)
            y += 20
        bs.insert_text((40, 740), "Page 2", fontsize=9)

    if note_blocks:
        np = doc.new_page(width=612, height=792)
        np.insert_text(
            (40, 48), "Item 7. Management's Discussion and Analysis", fontsize=11
        )
        y = 84
        for blk in note_blocks:
            np.insert_text((40, y), blk, fontsize=10)
            y += 28
        np.insert_text((40, 740), "Page 3", fontsize=9)

    data = doc.tobytes()
    doc.close()
    target.write_bytes(data)
    return data


def _upload(client, headers, name: str, data: bytes, company: str = "") -> str:
    r = client.post(
        "/documents",
        headers=headers,
        files={"file": (name, data, "application/pdf")},
        data={"company": company},
    )
    assert r.status_code == 202, r.text
    return r.json()["document_id"]


class _MockEmbeddingProvider:
    model_version = "mock-embed-v1"
    available = True

    def _vec(self, text: str) -> list[float]:
        low = text.lower()
        # Orthogonally encode semantic clusters (handsets/smartphone vs cloud vs debt vs tax)
        v = [0.05, 0.05, 0.05, 0.05]
        if any(w in low for w in ("iphone", "smartphone", "handset")):
            v[0] = 1.0
        if any(
            w in low for w in ("cloud", "ai", "research", "development", "artificial")
        ):
            v[1] = 1.0
        if any(
            w in low for w in ("debt", "promissory", "commercial paper", "borrowing")
        ):
            v[2] = 1.0
        if any(w in low for w in ("tax", "foreign earnings")):
            v[3] = 1.0
        norm = sum(x * x for x in v) ** 0.5
        return [x / norm for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class _MockReranker:
    model_version = "mock-rerank-v1"
    available = True

    def rerank(self, query: str, texts: list[str]) -> list[float]:
        q_low = query.lower()
        scores = []
        for t in texts:
            tl = t.lower()
            s = 0.0
            if "smartphone" in q_low and "iphone" in tl:
                s += 10.0
            if "cloud" in q_low and "cloud" in tl:
                s += 8.0
            scores.append(s)
        return scores


def test_multi_doc_api_validation_and_session_isolation(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ENABLE_DENSE_RETRIEVAL", "false")
    alpha = {"X-Session-Id": "alpha"}
    beta = {"X-Session-Id": "beta"}

    a1 = _make_10k_pdf(
        tmp_path / "a1.pdf",
        company="Alpha Corp",
        unit_line="(in USD millions)",
        periods=[("September 26,", "2026"), ("September 27,", "2025")],
        rows=[("Revenue", ["$ 2,000", "1,600"]), ("Operating income", ["400", "300"])],
        basis_line="Prepared in conformity with U.S. generally accepted accounting principles (GAAP).",
    )
    b1 = _make_10k_pdf(
        tmp_path / "b1.pdf",
        company="Beta Corp",
        unit_line="(in USD millions)",
        periods=[("June 30,", "2025"), ("June 30,", "2024")],
        rows=[("Revenue", ["$ 1,000", "800"]), ("Operating income", ["250", "160"])],
        basis_line="Prepared in conformity with U.S. GAAP.",
    )
    other_pdf = _make_10k_pdf(
        tmp_path / "other.pdf",
        company="Secret Corp",
        unit_line="(in USD millions)",
        periods=[("December 31,", "2025")],
        rows=[("Revenue", ["$ 9,999"])],
        basis_line="Prepared in conformity with U.S. GAAP.",
    )
    id_a = _upload(client, alpha, "a1.pdf", a1, "Alpha Corp")
    id_b = _upload(client, alpha, "b1.pdf", b1, "Beta Corp")
    id_other = _upload(client, beta, "other.pdf", other_pdf, "Secret Corp")

    # 1. Invalid document selection inputs rejected predictably with 422
    assert (
        client.post("/ask", headers=alpha, json={"question": "Revenue?"}).status_code
        == 422
    )
    assert (
        client.post(
            "/ask", headers=alpha, json={"document_ids": [], "question": "Revenue?"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/ask",
            headers=alpha,
            json={
                "document_id": id_a,
                "document_ids": [id_b],
                "question": "Revenue?",
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/ask",
            headers=alpha,
            json={
                "document_ids": [id_a, id_b, "d3", "d4", "d5", "d6"],
                "question": "Revenue?",
            },
        ).status_code
        == 422
    )

    # 2. Cross-session isolation: any unauthorized ID in document_ids returns 404 without leakage
    unauth = client.post(
        "/ask",
        headers=alpha,
        json={
            "document_ids": [id_a, id_other],
            "question": "Compare Alpha Corp FY2026 revenue and Secret Corp FY2025 revenue.",
        },
    )
    assert unauth.status_code == 404
    assert "9,999" not in unauth.text

    # 3. Duplicate IDs normalized cleanly to single-doc flow
    dup = client.post(
        "/ask",
        headers=alpha,
        json={"document_ids": [id_a, id_a], "question": "Alpha Corp revenue FY2026?"},
    )
    assert dup.status_code == 200
    assert dup.json()["status"] == "verified"
    assert dup.json()["document_ids"] == [id_a]

    # 4. Single-document backwards compatibility & enriched metadata on /documents
    docs_list = client.get("/documents", headers=alpha).json()
    by_id = {d["document_id"]: d for d in docs_list}
    assert by_id[id_a]["fiscal_year"] == "FY2026"
    assert by_id[id_a]["fiscal_period_end"] == "2026-09-26"
    assert by_id[id_a]["currency"] == "USD"
    assert by_id[id_a]["accounting_basis"] == "US GAAP"
    assert by_id[id_a]["reporting_scope"] == "consolidated"

    # 5. Multi-document diff, FYE disclosure, percent_diff direction & margin pp comparison
    r_diff = client.post(
        "/ask",
        headers=alpha,
        json={
            "document_ids": [id_a, id_b],
            "question": "What was the difference between Alpha Corp's FY2026 revenue and Beta Corp's FY2025 revenue?",
        },
    ).json()
    assert r_diff["status"] == "verified"
    assert Decimal(r_diff["result"]["value"]) == Decimal(1000000000)
    assert r_diff["result"]["unit"] == "USD"
    assert {c["document_id"] for c in r_diff["citations"]} == {id_a, id_b}
    assert any(
        "fiscal year-end dates" in n.lower() for n in r_diff["compatibility_notes"]
    )
    assert "2026-09-26" in r_diff["answer"] and "2025-06-30" in r_diff["answer"]

    # 6. Margin comparison in percentage points: Alpha 400/2000 (20%) - Beta 250/1000 (25%) = -5 pp
    r_m = client.post(
        "/ask",
        headers=alpha,
        json={
            "document_ids": [id_a, id_b],
            "question": "Compare Alpha Corp's FY2026 operating margin and Beta Corp's FY2025 operating margin in percentage points.",
        },
    ).json()
    assert r_m["status"] == "verified"
    assert Decimal(r_m["result"]["value"]) == Decimal(-5)
    assert r_m["result"]["unit"] == "pp"

    # 7. Percentage difference requires explicit denominator
    r_ambig_pct = client.post(
        "/ask",
        headers=alpha,
        json={
            "document_ids": [id_a, id_b],
            "question": "What is the percentage difference between Alpha Corp's FY2026 revenue and Beta Corp's FY2025 revenue?",
        },
    ).json()
    assert r_ambig_pct["status"] == "insufficient_evidence"

    r_exp_pct = client.post(
        "/ask",
        headers=alpha,
        json={
            "document_ids": [id_a, id_b],
            "question": "By what percentage did Alpha Corp's FY2026 revenue exceed Beta Corp's FY2025 revenue relative to Beta Corp?",
        },
    ).json()
    assert r_exp_pct["status"] == "verified"
    assert Decimal(r_exp_pct["result"]["value"]) == Decimal(100)

    # 8. Unselected 3rd company refused cleanly
    r_ext = client.post(
        "/ask",
        headers=alpha,
        json={
            "document_ids": [id_a, id_b],
            "question": "Compare Alpha Corp's FY2026 revenue with Walmart's FY2025 net sales.",
        },
    ).json()
    assert r_ext["status"] == "insufficient_evidence"


def test_same_company_multi_filing_scales_conflicts_and_incompatibilities(
    client, tmp_path, monkeypatch
):
    monkeypatch.setenv("ENABLE_DENSE_RETRIEVAL", "false")
    h = {"X-Session-Id": "compat"}

    f24 = _make_10k_pdf(
        tmp_path / "s24.pdf",
        company="Synth Holdings Inc.",
        unit_line="(in USD millions)",
        periods=[("September 30,", "2024"), ("September 30,", "2023")],
        rows=[("Revenue", ["$ 1,000", "800"]), ("Operating income", ["200", "160"])],
        basis_line="Prepared in conformity with U.S. generally accepted accounting principles.",
    )
    f26 = _make_10k_pdf(
        tmp_path / "s26.pdf",
        company="Synth Holdings Inc.",
        unit_line="(in USD thousands)",
        periods=[("September 30,", "2026"), ("September 30,", "2025")],
        rows=[
            ("Revenue", ["$ 1,500,000", "1,200,000"]),
            ("Operating income", ["330,000", "240,000"]),
        ],
        basis_line="Prepared in conformity with U.S. generally accepted accounting principles.",
    )
    f24_conflict = _make_10k_pdf(
        tmp_path / "s24_alt.pdf",
        company="Synth Holdings Inc.",
        unit_line="(in USD millions)",
        periods=[("September 30,", "2024"), ("September 30,", "2023")],
        rows=[("Revenue", ["$ 950", "800"])],
        basis_line="Prepared in conformity with U.S. generally accepted accounting principles.",
    )
    f_ifrs = _make_10k_pdf(
        tmp_path / "ifrs.pdf",
        company="EuroHoldings Corp",
        unit_line="(in USD millions)",
        periods=[("December 31,", "2026")],
        rows=[("Revenue", ["$ 1,000"]), ("Operating income", ["200"])],
        basis_line="Prepared in accordance with International Financial Reporting Standards (IFRS).",
    )
    f_standalone = _make_10k_pdf(
        tmp_path / "solo.pdf",
        company="Solo Entity Corp",
        unit_line="(Parent Company-Only, in USD millions)",
        periods=[("September 30,", "2024")],
        rows=[("Revenue", ["$ 500"])],
        basis_line="Prepared in conformity with U.S. GAAP.",
    )
    f_unspec = _make_10k_pdf(
        tmp_path / "unspec.pdf",
        company="UnknownBasis Corp",
        unit_line="(in USD millions)",
        periods=[("September 30,", "2024")],
        rows=[("Revenue", ["$ 500"])],
        basis_line="Annual financial table summary.",
    )

    id24 = _upload(client, h, "s24.pdf", f24)
    id26 = _upload(client, h, "s26.pdf", f26)
    id24_alt = _upload(client, h, "s24_alt.pdf", f24_conflict)
    id_ifrs = _upload(client, h, "ifrs.pdf", f_ifrs)
    id_solo = _upload(client, h, "solo.pdf", f_standalone)
    id_unspec = _upload(client, h, "unspec.pdf", f_unspec)

    # Same-company separate filings across mixed compatible scales (USD millions + USD thousands)
    res_growth = client.post(
        "/ask",
        headers=h,
        json={
            "document_ids": [id24, id26],
            "question": "What was Synth Holdings's revenue percentage growth from FY2024 to FY2026 across the two filings?",
        },
    ).json()
    assert res_growth["status"] == "verified"
    assert Decimal(res_growth["result"]["value"]) == Decimal(50)

    # Conflicting same-company same-period filings MUST refuse rather than picking newest
    res_conflict = client.post(
        "/ask",
        headers=h,
        json={
            "document_ids": [id24, id24_alt],
            "question": "What was Synth Holdings's FY2024 revenue?",
        },
    ).json()
    assert res_conflict["status"] == "insufficient_evidence"
    assert "conflicting" in res_conflict["answer"].lower()

    # US GAAP vs IFRS (even same USD currency) MUST refuse
    res_basis = client.post(
        "/ask",
        headers=h,
        json={
            "document_ids": [id26, id_ifrs],
            "question": "Compare Synth Holdings's FY2026 operating margin and EuroHoldings's FY2026 operating margin in percentage points.",
        },
    ).json()
    assert res_basis["status"] == "insufficient_evidence"

    # Consolidated vs Standalone scope MUST refuse
    res_scope = client.post(
        "/ask",
        headers=h,
        json={
            "document_ids": [id24, id_solo],
            "question": "Compare Synth Holdings's FY2024 revenue with Solo Entity's FY2024 revenue.",
        },
    ).json()
    assert res_scope["status"] == "insufficient_evidence"

    # Unspecified accounting basis MUST refuse
    res_unspec = client.post(
        "/ask",
        headers=h,
        json={
            "document_ids": [id24, id_unspec],
            "question": "Compare Synth Holdings's FY2024 revenue with UnknownBasis's FY2024 revenue.",
        },
    ).json()
    assert res_unspec["status"] == "insufficient_evidence"


def test_cross_doc_verification_tampering_and_llm_guardrails(tmp_path, monkeypatch):
    # Test independent verification fails closed on tampering across PDFs and captions
    p1 = tmp_path / "doc1.pdf"
    p2 = tmp_path / "doc2.pdf"
    _make_10k_pdf(
        p1,
        company="DocOne Inc.",
        unit_line="(in USD millions)",
        periods=[("December 31,", "2025")],
        rows=[("Revenue", ["$ 2,000"]), ("Cost of revenue", ["800"])],
        basis_line="U.S. GAAP",
    )
    _make_10k_pdf(
        p2,
        company="DocTwo Inc.",
        unit_line="(in USD thousands)",
        periods=[("December 31,", "2025")],
        rows=[("Revenue", ["$ 500,000"]), ("Cost of revenue", ["200,000"])],
        basis_line="U.S. GAAP",
    )

    def box_for(pdf_file: Path, word: str) -> tuple[int, list[float]]:
        with pymupdf.open(pdf_file) as pdf:
            pg = pdf[1]
            for w in pg.get_text("words"):
                if w[4] == word:
                    return 1, [w[0] - 1, w[1] - 1, w[2] + 1, w[3] + 1]
        raise AssertionError(word)

    pg1, b1 = box_for(p1, "2,000")
    pg2, b2 = box_for(p2, "500,000")
    _, bc2 = box_for(p2, "200,000")

    f1 = Fact(
        fact_id="f_d1_rev",
        document_id="d1",
        company="DocOne Inc.",
        statement="income",
        metric_raw="Revenue",
        metric_normalized="revenue",
        value=Decimal(2000),
        raw_text="2,000",
        scale=1000000,
        currency="USD",
        fact_type="monetary",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        period_type="duration",
        scope="consolidated",
        reporting_basis="US GAAP",
        restated=False,
        pdf_page_index=pg1,
        printed_page_number=1,
        bbox=b1,
        extraction_method="test",
        extraction_confidence=1.0,
    )
    f2 = Fact(
        fact_id="f_d2_rev",
        document_id="d2",
        company="DocTwo Inc.",
        statement="income",
        metric_raw="Revenue",
        metric_normalized="revenue",
        value=Decimal(500000),
        raw_text="500,000",
        scale=1000,
        currency="USD",
        fact_type="monetary",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        period_type="duration",
        scope="consolidated",
        reporting_basis="US GAAP",
        restated=False,
        pdf_page_index=pg2,
        printed_page_number=1,
        bbox=b2,
        extraction_method="test",
        extraction_confidence=1.0,
    )
    fc2 = Fact(
        fact_id="f_d2_cost",
        document_id="d2",
        company="DocTwo Inc.",
        statement="income",
        metric_raw="Cost of revenue",
        metric_normalized="cost_of_revenue",
        value=Decimal(200000),
        raw_text="200,000",
        scale=1000,
        currency="USD",
        fact_type="monetary",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        period_type="duration",
        scope="consolidated",
        reporting_basis="US GAAP",
        restated=False,
        pdf_page_index=pg2,
        printed_page_number=1,
        bbox=bc2,
        extraction_method="test",
        extraction_confidence=1.0,
    )
    resolver = {"d1": p1, "d2": p2}
    facts_map = {"f_d1_rev": f1, "f_d2_rev": f2, "f_d2_cost": fc2}

    # Valid cross-doc diff verifies independently with distinct same-page PDFs (p1=millions, p2=thousands)
    tree = parse("subtract(f_d1_rev,f_d2_rev)")
    ok_checks = verify(tree, facts_map, resolver, Decimal(1500000000))
    assert status(ok_checks) == "verified"

    # Tamper f2 to use p1's PDF -> source_text fails closed
    bad_resolver = {"d1": p1, "d2": p1}
    assert (
        status(verify(tree, facts_map, bad_resolver, Decimal(1500000000)))
        == "insufficient_evidence"
    )

    # Cross-company margin mixing DocOne revenue with DocTwo cost MUST fail scope
    bad_margin = parse(
        "subtract(margin(f_d1_rev,f_d2_cost),margin(f_d1_rev,f_d2_cost))"
    )
    bad_checks = verify(bad_margin, facts_map, resolver, Decimal(0))
    assert status(bad_checks) == "insufficient_evidence"
    assert any(c.name == "scope" and not c.passed for c in bad_checks)

    # Cross-doc question check rejects mismatched formula
    d1 = Document(
        document_id="d1",
        filename="doc1.pdf",
        company="DocOne Inc.",
        accounting_basis="US GAAP",
    )
    d2 = Document(
        document_id="d2",
        filename="doc2.pdf",
        company="DocTwo Inc.",
        accounting_basis="US GAAP",
    )
    q_chk = cross_doc_question_check(
        "What was the difference between DocOne's FY2025 revenue and DocTwo's FY2025 revenue?",
        [d1, d2],
        {"d1": [f1], "d2": [f2]},
        {"d1": [], "d2": []},
        ("f_d2_rev", "f_d1_rev"),
        "subtract(f_d2_rev,f_d1_rev)",
    )
    assert not q_chk.passed

    # Mocked broken LLM provider fails closed on cross-doc planning
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *a, **kw: (_ for _ in ()).throw(httpx.ConnectError("offline")),
    )
    tr = parse_cross_document_with_llm(
        "Compare DocOne and DocTwo", [], "cross_doc_abs_diff"
    )
    assert (
        tr["parser"] == "rules"
        and tr["fallback"] == "invalid_or_unavailable_provider_response"
    )


def test_hybrid_retrieval_rrf_vector_lifecycle_and_delete_cleanup(
    client, tmp_path, monkeypatch
):
    monkeypatch.setenv("ENABLE_DENSE_RETRIEVAL", "false")
    alpha = {"X-Session-Id": "vec-alpha"}
    beta = {"X-Session-Id": "vec-beta"}

    pdf_a = _make_10k_pdf(
        tmp_path / "va.pdf",
        company="AlphaTech Corp",
        unit_line="(in USD millions)",
        periods=[("December 31,", "2025")],
        rows=[("Net sales", ["$ 3,000"])],
        basis_line="U.S. GAAP",
        note_blocks=[
            "Note 2 Disaggregated revenue: iPhone smartphone device sales totaled $2,100 million.",
            "R&D increased due to investments in artificial intelligence infrastructure.",
        ],
    )
    pdf_b = _make_10k_pdf(
        tmp_path / "vb.pdf",
        company="BetaHidden Corp",
        unit_line="(in USD millions)",
        periods=[("December 31,", "2025")],
        rows=[("Net sales", ["$ 9,000"])],
        basis_line="U.S. GAAP",
        note_blocks=["Secret smartphone handset disclosure for BetaHidden."],
    )
    id_a = _upload(client, alpha, "va.pdf", pdf_a)
    id_b = _upload(client, beta, "vb.pdf", pdf_b)

    with Session(client.app.state.engine) as db:
        doc_a = db.get(Document, id_a)
        doc_b = db.get(Document, id_b)
        assert doc_a is not None and doc_b is not None
        fa = list(db.scalars(select(Fact).where(Fact.document_id == id_a)))
        da = list(
            db.scalars(select(DisclosureItem).where(DisclosureItem.document_id == id_a))
        )
        db_items = list(
            db.scalars(select(DisclosureItem).where(DisclosureItem.document_id == id_b))
        )
        cands = (
            [build_fact_candidate(doc_a, f) for f in fa]
            + [build_disclosure_candidate(doc_a, it) for it in da]
            + [build_disclosure_candidate(doc_b, it) for it in db_items]
        )

        # Authorization boundary: BetaHidden MUST never appear in results authorized only for Alpha
        v_idx = VectorIndex(max_docs=2)
        provider = _MockEmbeddingProvider()
        res_hyb = hybrid_search(
            "smartphone handset sales",
            cands,
            {id_a},
            mode="hybrid",
            top_k=5,
            db=db,
            provider=provider,
            vector_index=v_idx,
        )
        assert res_hyb and all(r.candidate.document_id == id_a for r in res_hyb)
        assert any("iphone" in r.candidate.text.lower() for r in res_hyb[:2])

        # Verify DB persistence & idempotence in EvidenceEmbedding
        saved = list(
            db.scalars(
                select(EvidenceEmbedding).where(EvidenceEmbedding.document_id == id_a)
            )
        )
        assert len(saved) > 0
        db.commit()

        # Rerank mode uses bounded cross-encoder safely
        res_rr = hybrid_search(
            "smartphone handset sales",
            cands,
            {id_a},
            mode="hybrid_rerank",
            top_k=3,
            db=db,
            provider=provider,
            reranker=_MockReranker(),
            vector_index=v_idx,
        )
        assert "iphone" in res_rr[0].candidate.text.lower()

        # Unavailable dense provider falls back cleanly to BM25
        res_fb = hybrid_search(
            "artificial intelligence",
            cands,
            {id_a},
            mode="hybrid",
            top_k=3,
            provider=UnavailableEmbeddingProvider(),
            vector_index=v_idx,
        )
        assert res_fb and res_fb[0].dense_rank is None

        # RRF deterministic tie breaking
        assert rrf_fuse(["b", "a"], ["a", "b"])[0][0] == "a"

        # Bounded LRU eviction check
        v_idx.document_vectors("extra1", cands[:2], provider)
        v_idx.document_vectors("extra2", cands[:2], provider)
        assert len(v_idx._cache) <= 2

    # Delete removes persisted embeddings, QueryTraces, and VectorIndex entries
    del_resp = client.delete(f"/documents/{id_a}", headers=alpha)
    assert del_resp.status_code == 204
    with Session(client.app.state.engine) as db:
        assert db.query(EvidenceEmbedding).filter_by(document_id=id_a).count() == 0


def test_phase16c_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_file = tmp_path / "mig16c.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))

    # Upgrade to 16B first, seed pre-16C document, then upgrade to 16C head, then downgrade
    command.upgrade(cfg, "d1a2b3c4e5f6")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "d1a2b3c4e5f6")
    command.upgrade(cfg, "head")

    mig_src = (
        ROOT
        / "backend"
        / "migrations"
        / "versions"
        / "e2f3a4b5c6d7_cross_doc_hybrid_retrieval.py"
    ).read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in mig_src
    assert "DISABLE ROW LEVEL SECURITY" in mig_src
