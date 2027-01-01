"""Standalone read-only fair-evaluation summarizer (Team 4 scratch tool).

Consumes an already-produced FinanceBench-style summary JSON (or generic sealed
record list) without modifying official graders, historical reports, gold data,
or sealed predictions. Never treats missing fields as zero and never grades
unreviewed narrative answers as correct or wrong.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _rate(hits: int | None, total: int | None) -> dict[str, Any]:
    if hits is None or total is None:
        return {"hits": hits, "total": total, "pct": None}
    return {
        "hits": hits,
        "total": total,
        "pct": round(100.0 * hits / total, 1) if total else None,
    }


def _safe_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def summarize_graded_report(report: dict[str, Any]) -> dict[str, Any]:
    """Summarize a FinanceBench-style `summary.json` produced by `grade.py`."""
    graded_numeric = report.get("graded_numeric")
    narrative_review = report.get("narrative_review")
    citation_rows = report.get("citation_rows")
    if graded_numeric is None:
        raise ValueError("Input report is missing 'graded_numeric' list.")
    if not isinstance(graded_numeric, list):
        raise TypeError("Input report 'graded_numeric' must be a list.")

    nar_list = narrative_review if isinstance(narrative_review, list) else []
    total_questions = len(graded_numeric) + len(nar_list)
    num_total = len(graded_numeric)

    correct = 0
    wrong = 0
    refused = 0
    exec_errors = 0
    incorrectly_verified = 0
    incorrectly_verified_with_caveats = 0
    answered_numeric = 0
    unit_ok = 0
    sign_ok = 0
    sign_denom = 0
    scale_ok = 0

    for row in graded_numeric:
        exec_status = row.get("execution_status")
        sys_status = row.get("system_status")
        comp = row.get("comparison")
        qscale = row.get("question_scale_aware_comparison")
        mag = row.get("magnitude_and_sign_comparison")

        if exec_status is not None and exec_status != "ok":
            exec_errors += 1
            continue
        if sys_status == "insufficient_evidence":
            refused += 1
            continue
        if sys_status in {"verified", "verified_with_caveats"}:
            answered_numeric += 1
            is_correct = bool(comp and comp.get("tolerance_with_unit") is True)
            if is_correct:
                correct += 1
            else:
                wrong += 1
                if sys_status == "verified":
                    incorrectly_verified += 1
                else:
                    incorrectly_verified_with_caveats += 1
            if (
                comp
                and comp.get("unit_match") is True
                and comp.get("currency_match") is True
            ):
                unit_ok += 1
            if (
                isinstance(mag, dict)
                and mag.get("magnitude_tolerance_with_unit") is True
            ):
                sign_denom += 1
                if mag.get("sign_match") is True:
                    sign_ok += 1
            if qscale and qscale.get("tolerance_with_unit") is True:
                scale_ok += 1

    # Keep narrative answers strictly separated from numeric correctness.
    nar_pending = 0
    nar_reviewed_correct = 0
    nar_reviewed_wrong = 0
    nar_refused = 0
    nar_exec_errors = 0
    for item in nar_list:
        if item.get("execution_status") not in (None, "ok"):
            nar_exec_errors += 1
            continue
        if item.get("system_status") == "insufficient_evidence":
            nar_refused += 1
            continue
        review = item.get("human_review") or {}
        verdict = review.get("correctness")
        if verdict is None:
            nar_pending += 1
        elif verdict == "correct":
            nar_reviewed_correct += 1
        elif verdict in {"incorrect", "wrong"}:
            nar_reviewed_wrong += 1
        else:
            nar_pending += 1

    # Answerability labels (only computed when explicitly present on rows).
    labeled_rows = [
        r for r in (*graded_numeric, *nar_list) if isinstance(r.get("answerable"), bool)
    ]
    if labeled_rows:
        correct_refusals = sum(
            1
            for r in labeled_rows
            if r["answerable"] is False
            and r.get("system_status") == "insufficient_evidence"
        )
        over_refusals = sum(
            1
            for r in labeled_rows
            if r["answerable"] is True
            and r.get("system_status") == "insufficient_evidence"
        )
        unanswerable_total = sum(1 for r in labeled_rows if r["answerable"] is False)
        answerable_total = sum(1 for r in labeled_rows if r["answerable"] is True)
    else:
        correct_refusals = None
        over_refusals = None
        unanswerable_total = None
        answerable_total = None

    # Page-level citation metrics (explicitly labeled as page-level).
    cit_level = "page_level"
    if isinstance(citation_rows, list) and citation_rows:
        pred_pages_total = sum(
            len(r.get("predicted_pages_zero_idx") or []) for r in citation_rows
        )
        gold_pages_total = sum(
            len(r.get("gold_evidence_pages_zero_idx") or []) for r in citation_rows
        )
        page_hits = sum(len(r.get("matching_pages") or []) for r in citation_rows)
        cit_precision = _rate(page_hits, pred_pages_total)
        cit_recall = _rate(page_hits, gold_pages_total)
    else:
        cit_precision = _rate(None, None)
        cit_recall = _rate(None, None)

    return {
        "schema_version": 1,
        "read_only": True,
        "total_questions": total_questions,
        "numeric": {
            "total_numeric_questions": num_total,
            "answered": answered_numeric,
            "correct": correct,
            "wrong": wrong,
            "refused": refused,
            "execution_errors": exec_errors,
            "incorrectly_verified": incorrectly_verified,
            "incorrectly_verified_with_caveats": incorrectly_verified_with_caveats,
            "answer_coverage": _rate(answered_numeric, num_total),
            "accuracy_among_answered": _rate(correct, answered_numeric),
            "strict_overall_accuracy": _rate(correct, num_total),
            "unit_and_currency_correct_among_answered": _rate(
                unit_ok, answered_numeric
            ),
            "sign_correct_among_magnitude_matches": _rate(sign_ok, sign_denom)
            if sign_denom
            else _rate(None, None),
            "question_scale_aware_correct": _rate(scale_ok, num_total),
        },
        "narrative": {
            "total_narrative_questions": len(nar_list),
            "pending_human_review": nar_pending,
            "reviewed_correct": nar_reviewed_correct,
            "reviewed_wrong": nar_reviewed_wrong,
            "refused": nar_refused,
            "execution_errors": nar_exec_errors,
            "note": "Unreviewed narratives are never classified as correct or wrong.",
        },
        "refusal_breakdown": {
            "labeled_question_count": len(labeled_rows) if labeled_rows else None,
            "correct_refusals": _rate(correct_refusals, unanswerable_total),
            "over_refusals": _rate(over_refusals, answerable_total),
            "note": (
                "Computed only when explicit boolean 'answerable' labels exist."
                if not labeled_rows
                else "Computed over explicitly labeled rows only."
            ),
        },
        "citations": {
            "granularity": cit_level,
            "page_precision": cit_precision,
            "page_recall_vs_annotations": cit_recall,
            "note": "Page-level agreement does not prove cell-level or text-level support.",
        },
        "overall_execution_errors": exec_errors + nar_exec_errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "summary_json", type=Path, help="Path to a graded summary.json file"
    )
    args = parser.parse_args()
    data = json.loads(args.summary_json.read_text(encoding="utf-8"))
    print(json.dumps(summarize_graded_report(data), indent=2))


if __name__ == "__main__":
    main()
