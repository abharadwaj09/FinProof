"""Synthetic unit tests for the Team 4 read-only fair-evaluation helper."""

from __future__ import annotations

import pytest

from evaluation.scratch.fair_eval_summary import summarize_graded_report


def test_summarize_graded_report_counts_incorrectly_verified_and_caveats():
    report = {
        "graded_numeric": [
            {
                "execution_status": "ok",
                "system_status": "verified",
                "comparison": {
                    "tolerance_with_unit": True,
                    "unit_match": True,
                    "currency_match": True,
                },
                "question_scale_aware_comparison": {"tolerance_with_unit": True},
                "magnitude_and_sign_comparison": {
                    "magnitude_tolerance_with_unit": True,
                    "sign_match": True,
                },
            },
            {
                "execution_status": "ok",
                "system_status": "verified",
                "comparison": {
                    "tolerance_with_unit": False,
                    "unit_match": True,
                    "currency_match": True,
                },
                "question_scale_aware_comparison": {"tolerance_with_unit": False},
                "magnitude_and_sign_comparison": {
                    "magnitude_tolerance_with_unit": True,
                    "sign_match": False,
                },
            },
            {
                "execution_status": "ok",
                "system_status": "verified_with_caveats",
                "comparison": {
                    "tolerance_with_unit": False,
                    "unit_match": False,
                    "currency_match": True,
                },
            },
            {
                "execution_status": "ok",
                "system_status": "insufficient_evidence",
                "comparison": None,
            },
            {
                "execution_status": "http_error",
                "system_status": None,
                "comparison": None,
            },
        ],
        "narrative_review": [
            {
                "execution_status": "ok",
                "system_status": "verified",
                "human_review": {"correctness": None},
            },
            {
                "execution_status": "ok",
                "system_status": "insufficient_evidence",
                "human_review": {"correctness": None},
            },
        ],
        "citation_rows": [
            {
                "predicted_pages_zero_idx": [4, 5],
                "gold_evidence_pages_zero_idx": [4],
                "matching_pages": [4],
            }
        ],
    }

    summary = summarize_graded_report(report)
    num = summary["numeric"]
    assert summary["total_questions"] == 7
    assert num["total_numeric_questions"] == 5
    assert num["answered"] == 3
    assert num["correct"] == 1
    assert num["wrong"] == 2
    assert num["refused"] == 1
    assert num["execution_errors"] == 1
    assert num["incorrectly_verified"] == 1
    assert num["incorrectly_verified_with_caveats"] == 1
    assert num["answer_coverage"] == {"hits": 3, "total": 5, "pct": 60.0}
    assert num["accuracy_among_answered"] == {"hits": 1, "total": 3, "pct": 33.3}
    assert num["strict_overall_accuracy"] == {"hits": 1, "total": 5, "pct": 20.0}
    assert num["unit_and_currency_correct_among_answered"] == {
        "hits": 2,
        "total": 3,
        "pct": 66.7,
    }
    assert num["sign_correct_among_magnitude_matches"] == {
        "hits": 1,
        "total": 2,
        "pct": 50.0,
    }

    nar = summary["narrative"]
    assert nar["total_narrative_questions"] == 2
    assert nar["pending_human_review"] == 1
    assert nar["reviewed_correct"] == 0
    assert nar["reviewed_wrong"] == 0
    assert nar["refused"] == 1

    # Missing answerability labels must stay None, never 0.
    ref = summary["refusal_breakdown"]
    assert ref["correct_refusals"] == {"hits": None, "total": None, "pct": None}
    assert ref["over_refusals"] == {"hits": None, "total": None, "pct": None}

    cit = summary["citations"]
    assert cit["granularity"] == "page_level"
    assert cit["page_precision"] == {"hits": 1, "total": 2, "pct": 50.0}
    assert cit["page_recall_vs_annotations"] == {"hits": 1, "total": 1, "pct": 100.0}


def test_summarize_graded_report_uses_explicit_answerability_labels():
    report = {
        "graded_numeric": [
            {
                "execution_status": "ok",
                "system_status": "insufficient_evidence",
                "answerable": False,
            },
            {
                "execution_status": "ok",
                "system_status": "insufficient_evidence",
                "answerable": True,
            },
        ],
        "narrative_review": [],
    }
    summary = summarize_graded_report(report)
    ref = summary["refusal_breakdown"]
    assert ref["correct_refusals"] == {"hits": 1, "total": 1, "pct": 100.0}
    assert ref["over_refusals"] == {"hits": 1, "total": 1, "pct": 100.0}
    assert summary["citations"]["page_precision"] == {
        "hits": None,
        "total": None,
        "pct": None,
    }


def test_summarize_graded_report_requires_graded_numeric():
    with pytest.raises(ValueError, match="graded_numeric"):
        summarize_graded_report({})
