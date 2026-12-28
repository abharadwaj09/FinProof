import json
from decimal import Decimal
from pathlib import Path

import pymupdf
import pytest

from evaluation.financebench.download import select_documents, validate_pdf_file
from evaluation.financebench.grade import (
    apply_question_currency_scale,
    classify_taxonomy,
    compare_magnitude_quantities,
    compare_quantities,
    grade_predictions,
    interpret_explicit_ratio_gold,
    is_valid_bbox,
    parse_gold_numeric,
    parse_system_quantity,
)
from evaluation.financebench.run import (
    load_blind_questions,
    peak_rss_mb,
    verify_baseline_integrity,
)


def _write_minimal_pdf(path: Path, pages: int = 2) -> None:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i}")
    doc.save(path)
    doc.close()


def test_validate_pdf_file_accepts_valid_pdf(tmp_path: Path):
    pdf_path = tmp_path / "sample.pdf"
    _write_minimal_pdf(pdf_path, pages=3)

    result = validate_pdf_file(pdf_path, [0, 2])
    assert result["pdf_signature_valid"] is True
    assert result["pymupdf_open_ok"] is True
    assert result["page_count"] == 3
    assert result["evidence_pages_valid"] is True
    assert result["invalid_evidence_pages"] == []
    assert len(result["sha256"]) == 64


def test_validate_pdf_file_rejects_html_error_page(tmp_path: Path):
    bad = tmp_path / "error.pdf"
    bad.write_text("<html><body>403 Forbidden</body></html>", encoding="utf-8")

    with pytest.raises(ValueError, match="Invalid PDF signature"):
        validate_pdf_file(bad, [0])


def test_validate_pdf_file_flags_out_of_range_evidence_pages(tmp_path: Path):
    pdf_path = tmp_path / "short.pdf"
    _write_minimal_pdf(pdf_path, pages=2)

    result = validate_pdf_file(pdf_path, [0, 5])
    assert result["evidence_pages_valid"] is False
    assert result["invalid_evidence_pages"] == [5]


def test_select_documents_filters_by_split():
    manifest = {
        "documents": [
            {"doc_name": "A", "company": "Alpha"},
            {"doc_name": "B", "company": "Beta"},
        ],
        "split": {
            "held_out": {"question_ids": ["q2"]},
            "development": {"question_ids": ["q1"]},
        },
    }
    rows = [
        {"financebench_id": "q1", "doc_name": "A"},
        {"financebench_id": "q2", "doc_name": "B"},
    ]
    assert [d["doc_name"] for d in select_documents(manifest, rows, "held_out")] == [
        "B"
    ]
    assert [d["doc_name"] for d in select_documents(manifest, rows, "all")] == [
        "A",
        "B",
    ]


def test_load_blind_questions_strips_gold_fields(tmp_path: Path):
    qfile = tmp_path / "q.jsonl"
    row = {
        "financebench_id": "fb_1",
        "company": "Acme",
        "doc_name": "ACME_2024_10K",
        "question_type": "metrics-generated",
        "question": "What was revenue?",
        "answer": "$100.00",
        "justification": "From page 10",
        "evidence": [{"doc_name": "ACME_2024_10K", "evidence_page_num": 10}],
    }
    qfile.write_text(json.dumps(row) + "\n", encoding="utf-8")
    manifest = {"split": {"held_out": {"question_ids": ["fb_1"]}}}

    blind = load_blind_questions(qfile, manifest, "held_out")
    assert len(blind) == 1
    assert set(blind[0]) == {
        "financebench_id",
        "company",
        "doc_name",
        "question_type",
        "question",
    }
    assert "answer" not in blind[0]
    assert "evidence" not in blind[0]
    assert "justification" not in blind[0]


def test_parse_gold_and_compare_quantities_decimal():
    gold = parse_gold_numeric("$10,500 million")
    assert gold is not None
    assert gold.value == Decimal(10500000000)
    assert gold.unit_kind == "currency"
    assert gold.currency == "USD"

    pred = parse_system_quantity(
        {
            "result": {
                "value": "10500000000",
                "result_type": "currency",
                "unit": "USD",
                "representation": "base_units",
            }
        }
    )
    assert pred is not None
    cmp = compare_quantities(gold, pred)
    assert cmp["exact_with_unit"] is True
    assert cmp["tolerance_with_unit"] is True

    # Currency mismatch must fail unit/currency correctness
    eur_pred = parse_system_quantity(
        {
            "result": {
                "value": "10500000000",
                "result_type": "currency",
                "unit": "EUR",
                "representation": "base_units",
            }
        }
    )
    assert eur_pred is not None
    cmp_eur = compare_quantities(gold, eur_pred)
    assert cmp_eur["exact_numeric_match"] is True
    assert cmp_eur["currency_match"] is False
    assert cmp_eur["exact_with_unit"] is False


def test_parse_gold_negative_parentheses_and_percent():
    neg = parse_gold_numeric("($12.50)")
    assert neg is not None
    assert neg.value == Decimal("-12.50")
    assert neg.currency == "USD"

    pct = parse_gold_numeric("33.01%")
    assert pct is not None
    assert pct.value == Decimal("33.01")
    assert pct.unit_kind == "percent"

    # Narrative gold answer must return None (sent to human review)
    assert (
        parse_gold_numeric("Yes, operating margin expanded due to services mix.")
        is None
    )


def test_bbox_and_grade_predictions_separation():
    assert is_valid_bbox([1.0, 2.0, 3.0, 4.0]) is True
    assert is_valid_bbox([1.0, 2.0, 3.0]) is False
    assert is_valid_bbox([True, 2.0, 3.0, 4.0]) is False

    gold_rows = [
        {
            "financebench_id": "q_num",
            "company": "Acme",
            "doc_name": "ACME_2024_10K",
            "question_type": "metrics-generated",
            "question": "Revenue?",
            "answer": "$10.00 million",
            "justification": "p. 4",
            "evidence": [{"evidence_page_num": 4}],
        },
        {
            "financebench_id": "q_nar",
            "company": "Acme",
            "doc_name": "ACME_2024_10K",
            "question_type": "domain-relevant",
            "question": "Did liquidity improve?",
            "answer": "Yes, cash increased.",
            "justification": "p. 5",
            "evidence": [{"evidence_page_num": 5}],
        },
    ]
    artifact = {
        "split": "held_out",
        "split_label": "public, pre-registered, issuer-held-out (not blind)",
        "integrity": {
            "required_baseline_commit": "1cc29fcb",
            "backend_app_matches_baseline": True,
        },
        "config": {"llm_provider": "none"},
        "peak_rss_mb": 100.0,
        "ingestion": [
            {"doc_name": "ACME_2024_10K", "status": "ready", "ingestion_ms": 500.0}
        ],
        "predictions": [
            {
                "financebench_id": "q_num",
                "company": "Acme",
                "doc_name": "ACME_2024_10K",
                "question_type": "metrics-generated",
                "question": "Revenue?",
                "execution_status": "ok",
                "latency_ms": 20.0,
                "response": {
                    "status": "verified",
                    "answer": "Revenue was $10 million.",
                    "result": {
                        "value": "10000000",
                        "result_type": "currency",
                        "unit": "USD",
                        "representation": "base_units",
                    },
                    "citations": [{"pdf_page_index": 4, "bbox": [1, 2, 3, 4]}],
                },
            },
            {
                "financebench_id": "q_nar",
                "company": "Acme",
                "doc_name": "ACME_2024_10K",
                "question_type": "domain-relevant",
                "question": "Did liquidity improve?",
                "execution_status": "ok",
                "latency_ms": 15.0,
                "response": {
                    "status": "insufficient_evidence",
                    "answer": "No matching metric.",
                    "result": None,
                    "citations": [],
                },
            },
        ],
    }
    pdf_manifest = {
        "counts": {"verified": 1, "failed": 0},
        "documents": [{"doc_name": "ACME_2024_10K", "status": "verified"}],
    }

    report = grade_predictions(artifact, gold_rows, pdf_manifest)
    assert report["numeric_summary"]["total_numeric_questions"] == 1
    assert report["numeric_summary"]["exact_with_unit_and_currency"]["hits"] == 1
    assert (
        report["numeric_summary"]["question_scale_aware_exact_with_unit_and_currency"][
            "hits"
        ]
        == 1
    )
    assert (
        report["numeric_summary"]["magnitude_tolerance_with_unit_and_currency"]["hits"]
        == 1
    )
    assert report["narrative_summary"]["total_narrative_questions"] == 1
    assert report["citation_summary"]["micro_page_precision"]["hits"] == 1
    assert report["citation_summary"]["citations_with_valid_bbox"]["hits"] == 1
    assert report["narrative_review"][0]["human_review"]["correctness"] is None


def test_verify_baseline_integrity_distinguishes_baseline_and_candidate():
    info = verify_baseline_integrity(require_backend_match=False)
    assert (
        info["required_baseline_commit"] == "1cc29fcbfdcd1fae6cf91ade9a84c4bde7500e83"
    )
    assert info["head_commit"]
    assert info["backend_app_matches_baseline"] is (
        info["backend_app_diff_sha256"] is None
    )
    assert info["evaluation_mode"] == (
        "baseline"
        if info["backend_app_matches_baseline"]
        else "post_baseline_candidate"
    )

    if info["backend_app_matches_baseline"]:
        strict = verify_baseline_integrity()
        assert strict["backend_app_matches_baseline"] is True
    else:
        with pytest.raises(RuntimeError, match="differs from required baseline"):
            verify_baseline_integrity()


def test_peak_rss_mb_returns_positive_number():
    rss = peak_rss_mb()
    assert isinstance(rss, float)
    assert rss > 0


def test_classify_taxonomy_maps_all_failure_modes():
    empty_cit = {
        "gold_evidence_pages_zero_idx": [1],
        "matching_pages": [],
        "citation_count": 0,
    }
    assert (
        classify_taxonomy(
            {
                "response": {
                    "answer": "No readable primary statement figures were found."
                }
            },
            "narrative_refused",
            empty_cit,
        )
        == "Extraction"
    )
    assert (
        classify_taxonomy(
            {"response": {"answer": "No matching metric found."}},
            "narrative_refused",
            empty_cit,
        )
        == "Retrieval"
    )
    assert (
        classify_taxonomy(
            {"response": {"answer": "I cannot match foo."}},
            "refused_unmatched_metric",
            empty_cit,
        )
        == "Question interpretation"
    )
    assert (
        classify_taxonomy(
            {"response": {"answer": "Wrong value."}},
            "wrong_value",
            empty_cit,
        )
        == "Reasoning/planning"
    )
    assert (
        classify_taxonomy(
            {"response": {"answer": "Unrelated excerpt."}},
            "narrative_pending_human_review",
            {**empty_cit, "citation_count": 2},
        )
        == "Verification"
    )
    assert (
        classify_taxonomy(
            {"response": {"answer": "Exact match."}},
            "correct",
            empty_cit,
        )
        == "Citation"
    )


def test_question_scale_aware_gold_handles_explicit_usd_millions():
    gold = parse_gold_numeric("$59268.00")
    assert gold is not None
    adjusted = apply_question_currency_scale(
        gold, "What were total assets? Answer in USD millions."
    )
    pred = parse_system_quantity(
        {
            "result": {
                "value": "59268000000",
                "result_type": "currency",
                "unit": "USD",
                "representation": "base_units",
            }
        }
    )

    assert adjusted.value == Decimal(59268000000)
    assert adjusted.scale_label == "question:million"
    assert pred is not None
    assert compare_quantities(adjusted, pred)["exact_with_unit"] is True


def test_question_scale_reports_capex_magnitude_and_sign_separately():
    gold = parse_gold_numeric("$4.60")
    assert gold is not None
    adjusted = apply_question_currency_scale(
        gold, "What was capital expenditure (in USD billions)?"
    )
    pred = parse_system_quantity(
        {
            "result": {
                "value": "-4625000000",
                "result_type": "currency",
                "unit": "USD",
                "representation": "base_units",
            }
        }
    )

    assert adjusted.value == Decimal(4600000000)
    assert pred is not None
    signed = compare_quantities(adjusted, pred)
    magnitude = compare_magnitude_quantities(adjusted, pred)
    assert signed["tolerance_with_unit"] is False
    assert magnitude["magnitude_tolerance_with_unit"] is True
    assert magnitude["sign_match"] is False


def test_question_scale_is_not_applied_twice_when_gold_has_scale_suffix():
    gold = parse_gold_numeric("$10.00 million")
    assert gold is not None
    adjusted = apply_question_currency_scale(gold, "Revenue in USD millions?")

    assert adjusted.value == Decimal(10000000)
    assert adjusted.scale_label == "million"


@pytest.mark.parametrize(
    "question",
    [
        "What was Acme's operating cash flow ratio in FY2024?",
        "Calculate the current ratio for FY2024.",
        "Determine the debt to equity ratio.",
    ],
)
def test_explicit_ratio_interpretation_preserves_raw_gold(question):
    gold = parse_gold_numeric("0.80")
    assert gold is not None
    interpreted = interpret_explicit_ratio_gold(gold, question)
    assert interpreted is not None and interpreted.unit_kind == "ratio"
    assert interpreted.value == gold.value and interpreted.raw == gold.raw
    assert gold.unit_kind == "number"
    pred = parse_system_quantity(
        {"result": {"value": "0.80", "result_type": "ratio", "unit": "x"}}
    )
    assert pred is not None
    assert not compare_quantities(gold, pred)["tolerance_with_unit"]
    assert compare_quantities(interpreted, pred)["tolerance_with_unit"]


@pytest.mark.parametrize(
    "answer,question",
    [
        ("0.80%", "What was the operating cash flow ratio?"),
        ("0.80x", "What was the operating cash flow ratio?"),
        ("$0.80", "What was the operating cash flow ratio?"),
        ("0.80 days", "What was the operating cash flow ratio?"),
        ("0.80 years", "What was the operating cash flow ratio?"),
        ("0.80 per share", "What was the operating cash flow ratio?"),
        ("0.80 million", "What was the operating cash flow ratio?"),
        ("0.80", "What was the operating cash flow ratio as a percentage?"),
        ("0.80", "What was revenue using the current ratio?"),
        ("0.80", "What was the change in current ratio?"),
        ("0.80", "What was revenue?"),
    ],
)
def test_ratio_interpretation_refuses_explicit_or_ambiguous_units(answer, question):
    gold = parse_gold_numeric(answer)
    assert gold is not None
    assert interpret_explicit_ratio_gold(gold, question) is None


def test_supplemental_ratio_grade_is_separate_from_strict_and_counts_refusals():
    question = "What was the operating cash flow ratio in FY2024?"
    common = {
        "company": "Acme",
        "doc_name": "ACME_2024_10K",
        "question_type": "metrics-generated",
        "question": question,
    }
    gold = [
        {
            **common,
            "financebench_id": key,
            "answer": "0.80",
            "evidence": [{"evidence_page_num": 1}],
        }
        for key in ("verified", "refused", "percent", "wrong-sign")
    ]
    results = {
        "verified": {
            "status": "verified",
            "result": {"value": "0.80", "result_type": "ratio", "unit": "x"},
        },
        "refused": {"status": "insufficient_evidence", "result": None},
        "percent": {
            "status": "verified",
            "result": {"value": "0.80", "result_type": "percent", "unit": "%"},
        },
        "wrong-sign": {
            "status": "verified",
            "result": {"value": "-0.80", "result_type": "ratio", "unit": "x"},
        },
    }
    predictions = [
        {
            **common,
            "financebench_id": key,
            "execution_status": "ok",
            "latency_ms": 1,
            "response": {**result, "citations": []},
        }
        for key, result in results.items()
    ]
    report = grade_predictions(
        {
            "predictions": predictions,
            "ingestion": [],
            "split": "development",
            "split_label": "synthetic",
            "integrity": {},
            "config": {},
        },
        gold,
        {"documents": []},
    )
    ns = report["numeric_summary"]
    assert ns["tolerance_with_unit_and_currency"]["hits"] == 0
    assert ns["explicit_ratio_unit_omitted_candidates"] == 4
    assert ns["supplemental_ratio_tolerance_with_unit"] == {
        "hits": 1,
        "total": 4,
        "pct": 25.0,
    }
    assert ns["supplemental_ratio_exact_with_unit"]["hits"] == 1


@pytest.mark.parametrize(
    "gold_text,result_type,unit,representation,expected",
    [
        ("42 days", "number", "days", "number", True),
        ("42 days", "number", "count", "number", False),
        ("42", "number", "days", "number", False),
        ("42 years", "number", "years", "number", True),
        ("42 years", "number", "days", "number", False),
        ("42 x", "ratio", "ratio", "fraction", True),
        ("42 x", "percent", "%", "percentage", False),
        ("42 pp", "percent", "pp", "percentage_points", True),
        ("42 pp", "percent", "%", "percentage", False),
        ("$42 per share", "currency", "USD/share", "base_units", True),
        ("$42 per share", "currency", "EUR/share", "base_units", False),
        ("$42 per share", "currency", "USD", "base_units", False),
        ("$42", "currency", "USD/share", "base_units", False),
    ],
)
def test_explicit_unit_dimensions(
    gold_text, result_type, unit, representation, expected
):
    gold = parse_gold_numeric(gold_text)
    pred = parse_system_quantity(
        {
            "result": {
                "value": "42",
                "result_type": result_type,
                "unit": unit,
                "representation": representation,
            }
        }
    )
    assert gold is not None and pred is not None
    assert compare_quantities(gold, pred)["tolerance_with_unit"] is expected


@pytest.mark.parametrize(
    "value,result_type,unit,representation",
    [
        ("NaN", "number", "days", "number"),
        ("Infinity", "currency", "USD", "base_units"),
        ("42", "number", "days", "fraction"),
        ("42", "ratio", "%", "fraction"),
        ("42", "currency", "days", "base_units"),
        ("42", "percent", "pp", "percentage"),
        ("42", "number", "unrecognized", "number"),
    ],
)
def test_invalid_result_metadata_is_not_scorable(
    value, result_type, unit, representation
):
    assert (
        parse_system_quantity(
            {
                "result": {
                    "value": value,
                    "result_type": result_type,
                    "unit": unit,
                    "representation": representation,
                }
            }
        )
        is None
    )


@pytest.mark.parametrize(
    "gold_text,pred_value,expected",
    [
        ("0.01%", "-0.01", False),
        ("-0.01%", "0.01", False),
        ("0%", "0.01", False),
        ("-0.01%", "0", False),
        ("0%", "-0", True),
        ("-0.01%", "-0.02", True),
    ],
)
def test_percent_tolerance_cannot_override_sign(gold_text, pred_value, expected):
    gold = parse_gold_numeric(gold_text)
    pred = parse_system_quantity(
        {"result": {"value": pred_value, "result_type": "percent", "unit": "%"}}
    )
    assert gold is not None and pred is not None
    assert compare_quantities(gold, pred)["tolerance_with_unit"] is expected


@pytest.mark.parametrize(
    "gold_text", ["$42 days", "USD42 EUR", "-($42)", "42% per share"]
)
def test_conflicting_gold_units_require_manual_review(gold_text):
    assert parse_gold_numeric(gold_text) is None


def test_zero_currency_requires_actual_zero():
    gold = parse_gold_numeric("$0")
    pred = parse_system_quantity(
        {"result": {"value": "0.01", "result_type": "currency", "unit": "USD"}}
    )
    assert gold is not None and pred is not None
    assert not compare_quantities(gold, pred)["tolerance_with_unit"]
    assert not compare_magnitude_quantities(gold, pred)["sign_match"]


def test_provider_modes_require_secure_key_and_default_off(monkeypatch):
    from evaluation.financebench.run import evaluation_config

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-test")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(ValueError, match="securely injected"):
        evaluation_config("hybrid", 10)
    monkeypatch.setenv("LLM_API_KEY", "test-secret")
    env, config = evaluation_config("deterministic", 10)
    assert env["LLM_API_KEY"] == "" and config["max_api_calls"] == 0
    env, config = evaluation_config("hybrid", 10)
    assert env["LLM_ROUTING"] == "rules_first" and config["llm_provider"] == "gemini"
    assert "test-secret" not in str(config)
    assert evaluation_config("api-assisted", 10)[1]["llm_routing"] == "api_first"
    monkeypatch.setenv("LLM_MIN_INTERVAL_SECONDS", "5")
    with pytest.raises(ValueError, match="Invalid provider interval"):
        evaluation_config("hybrid", 10)


def test_comparison_rejects_non_live_and_mismatched_arms():
    from copy import deepcopy

    from evaluation.financebench.compare import validate_arms

    base = {
        "split": "held_out",
        "integrity": {"head_commit": "same"},
        "manifest_sha256": "a",
        "pdf_manifest_sha256": "b",
        "question_file_sha256": "c",
        "counts": {"documents": 1, "documents_ready": 1},
        "config": {
            "provider_mode": "deterministic",
            "llm_provider": "none",
            "llm_model": "",
            "llm_routing": "api_first",
            "dense_retrieval": False,
            "reranking": False,
            "max_api_calls": 0,
            "min_interval_seconds": 0,
            "timeout_seconds": 8,
            "provider_usage": {
                "attempts": 0,
                "content_responses": 0,
                "budget_rejections": 0,
            },
        },
    }
    api, hybrid = deepcopy(base), deepcopy(base)
    for mode, routing, arm in (
        ("api-assisted", "api_first", api),
        ("hybrid", "rules_first", hybrid),
    ):
        arm["config"].update(
            provider_mode=mode,
            llm_provider="gemini",
            llm_model="gemini-test",
            llm_routing=routing,
            max_api_calls=10,
            min_interval_seconds=6.1,
            provider_usage={
                "attempts": 1,
                "content_responses": 1,
                "budget_rejections": 0,
            },
        )
    validate_arms([base, api, hybrid])
    hybrid["config"]["provider_usage"]["content_responses"] = 0
    with pytest.raises(ValueError, match="Live provider"):
        validate_arms([base, api, hybrid])
    hybrid["config"]["provider_usage"]["content_responses"] = 1
    hybrid["integrity"]["head_commit"] = "different"
    with pytest.raises(ValueError, match="integrity"):
        validate_arms([base, api, hybrid])


def test_groq_config_limits_and_exact_model(monkeypatch):
    from evaluation.financebench.run import evaluation_config

    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_API_KEY", "test-only")
    assert evaluation_config("api-assisted", 40)[1]["llm_provider"] == "groq"
    with pytest.raises(ValueError, match="at most 40"):
        evaluation_config("api-assisted", 41)
    monkeypatch.setenv("LLM_MODEL", "wrong/model")
    with pytest.raises(ValueError, match="supported LLM_MODEL"):
        evaluation_config("hybrid", 40)
