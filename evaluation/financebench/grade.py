"""Offline grader for sealed FinanceBench predictions.

Gold answers and annotated evidence pages are loaded exclusively in this module.
Separates deterministic Decimal numeric grading (exact and tolerance-based),
unit/currency checks, coverage/refusal counts, zero-indexed citation page
precision/recall, bounding-box presence, latency/resource stats, and a human
review sheet for narrative questions (never using string similarity as proof).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .integrity import (
    load_blind_question_bytes,
    read_frozen_inputs,
    verify_prediction_binding,
    verify_question_set,
)

SCALE_WORDS = {
    "thousand": Decimal(1000),
    "thousands": Decimal(1000),
    "k": Decimal(1000),
    "million": Decimal(1000000),
    "millions": Decimal(1000000),
    "m": Decimal(1000000),
    "mn": Decimal(1000000),
    "billion": Decimal(1000000000),
    "billions": Decimal(1000000000),
    "b": Decimal(1000000000),
    "bn": Decimal(1000000000),
}

QUESTION_CURRENCY_SCALE_RE = re.compile(
    r"\b(?:in\s+)?(?:USD|US\s+dollars?)\s+"
    r"(?P<scale>thousands?|millions?|billions?)\b",
    re.IGNORECASE,
)

CURRENCY_SYMBOLS = {
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
}

NUMERIC_GOLD_RE = re.compile(
    r"^\s*"
    r"(?P<neg_sign>[-−])?"
    r"(?P<open_paren>\()?"
    r"\s*(?P<cur_pre>\$|€|£|USD|EUR|GBP)?\s*"
    r"(?P<num>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s*(?P<unit_post>%|percent|pct|percentage\s+points?|pp|x|times|days|years|ratio|"
    r"thousand|thousands|million|millions|billion|billions|k|m|mn|b|bn)?"
    r"(?:\s+(?P<unit_post2>USD|EUR|GBP|per\s+share))?"
    r"\s*(?P<close_paren>\))?"
    r"\s*$",
    re.IGNORECASE,
)


@dataclass
class ParsedQuantity:
    value: Decimal  # normalized to base units (for money) or raw percent/ratio number
    unit_kind: str  # currency, per_share, percent, pp, ratio, number, days, years
    currency: str | None
    scale_label: str | None
    raw: str


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_gold_numeric(text: str) -> ParsedQuantity | None:
    """Parse strictly numeric-only FinanceBench gold answers into Decimal."""
    cleaned = text.strip().replace("\u00a0", " ")
    match = NUMERIC_GOLD_RE.match(cleaned)
    if not match:
        return None
    if bool(match.group("open_paren")) != bool(match.group("close_paren")):
        return None
    raw_num = match.group("num").replace(",", "")
    try:
        val = Decimal(raw_num)
    except InvalidOperation:
        return None
    if match.group("neg_sign") and match.group("open_paren"):
        return None
    if match.group("neg_sign") or match.group("open_paren"):
        val = -val

    cur_raw = (match.group("cur_pre") or "").lower()
    currency = CURRENCY_SYMBOLS.get(cur_raw)
    unit_post = (match.group("unit_post") or "").lower().strip()
    unit_post2 = (match.group("unit_post2") or "").lower().strip()
    suffix_currency = CURRENCY_SYMBOLS.get(unit_post2)
    if currency and suffix_currency and currency != suffix_currency:
        return None
    currency = currency or suffix_currency
    if (
        (currency or unit_post2 == "per share")
        and unit_post
        and unit_post not in SCALE_WORDS
    ):
        return None

    scale = Decimal(1)
    scale_label: str | None = None
    if unit_post in SCALE_WORDS:
        scale = SCALE_WORDS[unit_post]
        scale_label = unit_post
        val = val * scale

    if unit_post in {"%", "percent", "pct"}:
        kind = "percent"
    elif "percentage point" in unit_post or unit_post == "pp":
        kind = "pp"
    elif unit_post in {"x", "times", "ratio"}:
        kind = "ratio"
    elif unit_post in {"days", "years"}:
        kind = unit_post
    elif unit_post2 == "per share":
        kind = "per_share"
    elif currency:
        kind = "currency"
    else:
        kind = "number"

    return ParsedQuantity(
        value=val,
        unit_kind=kind,
        currency=currency,
        scale_label=scale_label,
        raw=text,
    )


def apply_question_currency_scale(
    gold: ParsedQuantity, question: str
) -> ParsedQuantity:
    """Apply an explicit question scale when the published gold omits that suffix.

    The raw parsed gold is retained separately. This helper only interprets an
    explicit USD scale in the question; it never guesses a scale from the value.
    """
    if gold.unit_kind != "currency" or gold.scale_label is not None:
        return gold
    match = QUESTION_CURRENCY_SCALE_RE.search(question)
    if not match:
        return gold
    label = match.group("scale").lower()
    base_label = label.rstrip("s")
    multiplier = SCALE_WORDS[label]
    return ParsedQuantity(
        value=gold.value * multiplier,
        unit_kind=gold.unit_kind,
        currency=gold.currency,
        scale_label=f"question:{base_label}",
        raw=gold.raw,
    )


_RATIO_TARGET = re.compile(
    r"\b(?:what (?:is|was|are|were)|calculate|compute|determine|find)\b"
    r"[^?!.]{0,160}?\bratio\b",
    re.IGNORECASE,
)
_RATIO_NON_TARGET = re.compile(
    r"\b(?:using|from|given|based on|assuming|according to|as input)\b",
    re.IGNORECASE,
)
_RATIO_AMBIGUOUS = re.compile(
    r"%|\b(?:percent\w*|pp|bps|basis points?|change|difference|growth|"
    r"compare\w*|increase\w*|decrease\w*|in (?:days|years|usd|eur|gbp|"
    r"thousands?|millions?|billions?))\b",
    re.IGNORECASE,
)


def interpret_explicit_ratio_gold(
    gold: ParsedQuantity, question: str
) -> ParsedQuantity | None:
    """Interpret a truly unlabeled numeric gold only for an explicit ratio target.

    This is a supplemental diagnostic, never a substitution for the raw gold
    grade. It neither converts percentages nor guesses units from a prediction.
    """
    if gold.unit_kind != "number" or gold.currency or gold.scale_label:
        return None
    match = NUMERIC_GOLD_RE.fullmatch(gold.raw.strip().replace("\u00a0", " "))
    if not match or any(match.group(k) for k in ("cur_pre", "unit_post", "unit_post2")):
        return None
    target = _RATIO_TARGET.search(question)
    if (
        target is None
        or _RATIO_NON_TARGET.search(target.group())
        or _RATIO_AMBIGUOUS.search(question)
    ):
        return None
    return ParsedQuantity(gold.value, "ratio", None, None, gold.raw)


def compare_magnitude_quantities(gold: ParsedQuantity, pred: ParsedQuantity) -> dict:
    """Report magnitude agreement separately from sign convention agreement."""
    gold_magnitude = ParsedQuantity(
        value=abs(gold.value),
        unit_kind=gold.unit_kind,
        currency=gold.currency,
        scale_label=gold.scale_label,
        raw=gold.raw,
    )
    pred_magnitude = ParsedQuantity(
        value=abs(pred.value),
        unit_kind=pred.unit_kind,
        currency=pred.currency,
        scale_label=pred.scale_label,
        raw=pred.raw,
    )
    comparison = compare_quantities(gold_magnitude, pred_magnitude)
    sign_match = _same_sign(gold.value, pred.value)
    return {
        "magnitude_exact_numeric_match": comparison["exact_numeric_match"],
        "magnitude_tolerance_numeric_match": comparison["tolerance_numeric_match"],
        "magnitude_tolerance_with_unit": comparison["tolerance_with_unit"],
        "sign_match": sign_match,
        "abs_magnitude_diff": comparison["abs_diff"],
        "relative_magnitude_diff": comparison["rel_diff"],
    }


def parse_system_quantity(response: dict | None) -> ParsedQuantity | None:
    """Extract the verified/computed Decimal result from a FinProof /ask response."""
    if not isinstance(response, dict):
        return None
    result = response.get("result")
    if not isinstance(result, dict):
        return None
    raw_value = str(result.get("value", "")).strip()
    try:
        val = Decimal(raw_value)
    except InvalidOperation:
        return None
    if not val.is_finite():
        return None
    result_type = str(result.get("result_type", "number")).lower()
    unit = str(result.get("unit", "") or "").strip().lower()
    rep = str(result.get("representation", "") or "").lower()
    currency = None
    # Check all three fields together: a conflicting unit/representation is
    # malformed, not an invitation to guess the intended dimension.
    if result_type == "percent":
        if unit == "pp" and rep in {"", "percentage_points"}:
            kind = "pp"
        elif unit == "%" and rep in {"", "percentage"}:
            kind = "percent"
        else:
            return None
    elif (
        result_type == "ratio"
        and unit in {"ratio", "x", "times"}
        and rep in {"", "fraction"}
    ):
        kind = "ratio"
    elif result_type == "currency" and rep in {"", "base_units"}:
        kind = "per_share" if unit.endswith("/share") else "currency"
        code = unit.removesuffix("/share")
        currency = CURRENCY_SYMBOLS.get(code)
        if currency is None and re.fullmatch(r"[a-z]{3}", code):
            currency = code.upper()
        if currency is None:
            return None
    elif result_type == "number" and rep in {"", "number"}:
        if unit in {"days", "years"}:
            kind = unit
        elif unit in {"", "number", "count", "scalar"}:
            kind = "number"
        else:
            return None
    else:
        return None
    return ParsedQuantity(
        value=val,
        unit_kind=kind,
        currency=currency,
        scale_label="base_units" if rep == "base_units" else None,
        raw=f"{raw_value} {unit}".strip(),
    )


def _same_sign(a: Decimal, b: Decimal) -> bool:
    return (a > 0) == (b > 0) and (a < 0) == (b < 0)


def compare_quantities(
    gold: ParsedQuantity,
    pred: ParsedQuantity,
    *,
    rel_tol: Decimal = Decimal("0.01"),
    abs_tol_pct: Decimal = Decimal("0.05"),
) -> dict:
    """Compare gold and predicted Decimal quantities without float arithmetic."""
    unit_match = gold.unit_kind == pred.unit_kind
    currency_match = (
        gold.currency == pred.currency
        if gold.unit_kind in {"currency", "per_share"} and unit_match
        else gold.currency is None and pred.currency is None
    )
    abs_diff = abs(pred.value - gold.value)
    if gold.value == 0:
        rel_diff: Decimal | None = Decimal(0) if abs_diff == 0 else None
        exact = abs_diff == 0
        within_tol = exact
    else:
        rel_diff = abs_diff / abs(gold.value)
        # Exact match treats rounding to gold's printed precision (e.g., 2 dp for $10.00 / %)
        # OR <= 0.0005 relative error as exact when values match up to rounding.
        exact = abs_diff == 0 or rel_diff <= Decimal("0.0005")
        if gold.unit_kind in {"percent", "pp"}:
            within_tol = rel_diff <= rel_tol or abs_diff <= abs_tol_pct
        else:
            within_tol = rel_diff <= rel_tol

    # Tolerance must never turn an opposite sign (or zero versus nonzero)
    # into a correct signed answer, even near zero percentage points.
    sign_match = _same_sign(gold.value, pred.value)
    within_tol = within_tol and sign_match
    exact = exact and sign_match
    return {
        "unit_match": unit_match,
        "currency_match": currency_match,
        "exact_numeric_match": exact,
        "tolerance_numeric_match": within_tol,
        "exact_with_unit": exact and unit_match and currency_match,
        "tolerance_with_unit": within_tol and unit_match and currency_match,
        "abs_diff": str(abs_diff),
        "rel_diff": str(rel_diff) if rel_diff is not None else None,
    }


def is_valid_bbox(bbox: object) -> bool:
    return (
        isinstance(bbox, list)
        and len(bbox) == 4
        and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            for v in bbox
        )
        and 0 <= bbox[0] < bbox[2]
        and 0 <= bbox[1] < bbox[3]
    )


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[lo], 2)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo), 2)


TAXONOMY_CATEGORIES = (
    "Extraction",
    "Retrieval",
    "Question interpretation",
    "Reasoning/planning",
    "Verification",
    "Citation",
)


def classify_taxonomy(
    pred: dict,
    failure_cat: str,
    citation_row: dict,
) -> str:
    """Map each non-passing question into the 6-category evaluation taxonomy."""
    if failure_cat == "correct":
        if (
            citation_row["gold_evidence_pages_zero_idx"]
            and not citation_row["matching_pages"]
        ):
            return "Citation"
        return "Passed"
    resp = pred.get("response") or {}
    msg = (
        resp.get("answer") or resp.get("clarification") or pred.get("error") or ""
    ).lower()
    if "no readable primary statement figures" in msg or (
        "not both available in this filing" in msg
    ):
        return "Extraction"
    if (
        failure_cat in {"http_error", "refused_unmatched_metric", "refused_other"}
        or "cannot match" in msg
        or "question_too_long" in msg
        or "which cash flow" in msg
        or "which period" in msg
        or "at most two metrics" in msg
    ):
        return "Question interpretation"
    if failure_cat == "narrative_pending_human_review":
        return "Verification"
    if failure_cat == "narrative_refused":
        if "no matching metric" in msg:
            return "Retrieval"
        return "Question interpretation"
    if failure_cat in {"wrong_value", "wrong_unit_or_currency", "no_numeric_result"}:
        return "Reasoning/planning"
    return "Question interpretation"


def classify_failure(pred: dict, grade_info: dict | None, gold_is_numeric: bool) -> str:
    exec_status = pred["execution_status"]
    if exec_status != "ok":
        return exec_status
    resp = pred.get("response") or {}
    status = resp.get("status")
    if not gold_is_numeric:
        return (
            "narrative_refused"
            if status == "insufficient_evidence"
            else "narrative_pending_human_review"
        )
    if status == "insufficient_evidence":
        reason = (resp.get("answer") or resp.get("clarification") or "").lower()
        if "which period" in reason or "fiscal year" in reason:
            return "refused_period"
        if "cannot match" in reason or "no matching" in reason:
            return "refused_unmatched_metric"
        if "not supported" in reason or "unsupported" in reason:
            return "refused_unsupported"
        return "refused_other"
    if grade_info is None:
        return "no_numeric_result"
    if grade_info["tolerance_with_unit"]:
        return "correct"
    if grade_info["tolerance_numeric_match"] and not (
        grade_info["unit_match"] and grade_info["currency_match"]
    ):
        return "wrong_unit_or_currency"
    return "wrong_value"


def rate(hits: int, total: int) -> dict:
    pct = round(100.0 * hits / total, 1) if total else None
    return {"hits": hits, "total": total, "pct": pct}


def grade_predictions(
    predictions_artifact: dict,
    gold_rows: list[dict],
    pdf_manifest: dict,
) -> dict:
    gold_map = {str(r["financebench_id"]): r for r in gold_rows}
    pdf_map = {d["doc_name"]: d for d in pdf_manifest["documents"]}

    graded_numeric: list[dict] = []
    narrative_review: list[dict] = []
    citation_rows: list[dict] = []
    failure_counts: Counter[str] = Counter()
    taxonomy_counts: Counter[str] = Counter()

    per_company: dict[str, dict] = defaultdict(
        lambda: {
            "total": 0,
            "numeric_total": 0,
            "numeric_exact": 0,
            "numeric_tol": 0,
            "numeric_tol_unit": 0,
            "answered": 0,
            "refused": 0,
            "errors": 0,
            "narrative_total": 0,
        }
    )
    per_category: dict[str, dict] = defaultdict(
        lambda: {
            "total": 0,
            "numeric_total": 0,
            "numeric_exact": 0,
            "numeric_tol": 0,
            "numeric_tol_unit": 0,
            "answered": 0,
            "refused": 0,
            "errors": 0,
            "narrative_total": 0,
        }
    )

    total_citations = 0
    citations_with_bbox = 0
    cited_page_hits_total = 0
    gold_pages_total = 0
    gold_pages_recalled = 0
    queries_with_citations = 0
    queries_with_full_page_recall = 0

    for pred in predictions_artifact["predictions"]:
        qid = pred["financebench_id"]
        gold = gold_map[qid]
        company = pred["company"]
        qtype = pred["question_type"]
        resp = pred.get("response") or {}
        exec_ok = pred["execution_status"] == "ok"
        status = resp.get("status") if exec_ok else None
        is_answered = exec_ok and status in {"verified", "verified_with_caveats"}
        is_refused = exec_ok and status == "insufficient_evidence"

        # Update totals
        for bucket in (per_company[company], per_category[qtype]):
            bucket["total"] += 1
            if not exec_ok:
                bucket["errors"] += 1
            elif is_answered:
                bucket["answered"] += 1
            elif is_refused:
                bucket["refused"] += 1

        # Citation evaluation against zero-indexed pdf_page_index
        gold_pages = sorted({item["evidence_page_num"] for item in gold["evidence"]})
        returned_citations = resp.get("citations") or [] if exec_ok else []
        pred_pages = sorted(
            {
                c["pdf_page_index"]
                for c in returned_citations
                if isinstance(c.get("pdf_page_index"), int)
                and not isinstance(c.get("pdf_page_index"), bool)
            }
        )
        overlap = sorted(set(pred_pages) & set(gold_pages))
        valid_bboxes = sum(
            1 for c in returned_citations if is_valid_bbox(c.get("bbox"))
        )
        total_citations += len(returned_citations)
        citations_with_bbox += valid_bboxes
        if pred_pages:
            queries_with_citations += 1
            cited_page_hits_total += len(overlap)
        gold_pages_total += len(gold_pages)
        gold_pages_recalled += len(overlap)
        if gold_pages and len(overlap) == len(gold_pages):
            queries_with_full_page_recall += 1

        citation_rows.append(
            {
                "financebench_id": qid,
                "company": company,
                "doc_name": pred["doc_name"],
                "question_type": qtype,
                "status": status or pred["execution_status"],
                "gold_evidence_pages_zero_idx": gold_pages,
                "predicted_pages_zero_idx": pred_pages,
                "matching_pages": overlap,
                "page_precision": rate(len(overlap), len(pred_pages)),
                "page_recall_vs_annotations": rate(len(overlap), len(gold_pages)),
                "citation_count": len(returned_citations),
                "citations_with_valid_bbox": valid_bboxes,
            }
        )

        # Numeric vs narrative separation
        gold_qty = parse_gold_numeric(gold["answer"])
        if gold_qty is not None:
            pred_qty = parse_system_quantity(resp) if is_answered else None
            comparison = (
                compare_quantities(gold_qty, pred_qty) if pred_qty is not None else None
            )
            question_scale_gold = apply_question_currency_scale(
                gold_qty, pred.get("question", "")
            )
            question_scale_comparison = (
                compare_quantities(question_scale_gold, pred_qty)
                if pred_qty is not None
                else None
            )
            ratio_gold = interpret_explicit_ratio_gold(
                gold_qty, gold.get("question", "")
            )
            ratio_comparison = (
                compare_quantities(ratio_gold, pred_qty)
                if ratio_gold is not None and pred_qty is not None
                else None
            )
            magnitude_comparison = (
                compare_magnitude_quantities(question_scale_gold, pred_qty)
                if pred_qty is not None
                else None
            )
            failure_cat = classify_failure(pred, comparison, True)
            taxonomy_cat = classify_taxonomy(pred, failure_cat, citation_rows[-1])
            failure_counts[failure_cat] += 1
            if taxonomy_cat != "Passed":
                taxonomy_counts[taxonomy_cat] += 1

            for bucket in (per_company[company], per_category[qtype]):
                bucket["numeric_total"] += 1
                if comparison:
                    if comparison["exact_numeric_match"]:
                        bucket["numeric_exact"] += 1
                    if comparison["tolerance_numeric_match"]:
                        bucket["numeric_tol"] += 1
                    if comparison["tolerance_with_unit"]:
                        bucket["numeric_tol_unit"] += 1

            graded_numeric.append(
                {
                    "financebench_id": qid,
                    "company": company,
                    "doc_name": pred["doc_name"],
                    "question_type": qtype,
                    "question": pred["question"],
                    "gold_answer": gold["answer"],
                    "gold_parsed": {
                        "value": str(gold_qty.value),
                        "unit_kind": gold_qty.unit_kind,
                        "currency": gold_qty.currency,
                        "scale_label": gold_qty.scale_label,
                    },
                    "execution_status": pred["execution_status"],
                    "system_status": status,
                    "system_answer": resp.get("answer")
                    if exec_ok
                    else pred.get("error"),
                    "system_parsed": (
                        {
                            "value": str(pred_qty.value),
                            "unit_kind": pred_qty.unit_kind,
                            "currency": pred_qty.currency,
                        }
                        if pred_qty
                        else None
                    ),
                    "comparison": comparison,
                    "question_scale_gold_parsed": {
                        "value": str(question_scale_gold.value),
                        "unit_kind": question_scale_gold.unit_kind,
                        "currency": question_scale_gold.currency,
                        "scale_label": question_scale_gold.scale_label,
                    },
                    "question_scale_aware_comparison": question_scale_comparison,
                    "explicit_ratio_unit_omitted": ratio_gold is not None,
                    "supplemental_ratio_comparison": ratio_comparison,
                    "magnitude_and_sign_comparison": magnitude_comparison,
                    "failure_category": failure_cat,
                    "taxonomy_category": taxonomy_cat,
                    "gold_evidence_pages_zero_idx": gold_pages,
                    "predicted_pages_zero_idx": pred_pages,
                    "latency_ms": pred.get("latency_ms"),
                }
            )
        else:
            failure_cat = classify_failure(pred, None, False)
            taxonomy_cat = classify_taxonomy(pred, failure_cat, citation_rows[-1])
            failure_counts[failure_cat] += 1
            if taxonomy_cat != "Passed":
                taxonomy_counts[taxonomy_cat] += 1
            for bucket in (per_company[company], per_category[qtype]):
                bucket["narrative_total"] += 1
            narrative_review.append(
                {
                    "financebench_id": qid,
                    "company": company,
                    "doc_name": pred["doc_name"],
                    "question_type": qtype,
                    "question": pred["question"],
                    "gold_answer": gold["answer"],
                    "gold_justification": gold.get("justification"),
                    "gold_evidence_pages_zero_idx": gold_pages,
                    "execution_status": pred["execution_status"],
                    "system_status": status,
                    "system_answer": resp.get("answer")
                    if exec_ok
                    else pred.get("error"),
                    "narrative_status": resp.get("narrative_status")
                    if exec_ok
                    else None,
                    "predicted_pages_zero_idx": pred_pages,
                    "taxonomy_category": taxonomy_cat,
                    "human_review": {
                        "correctness": None,
                        "grounding": None,
                        "reviewer_notes": "needs human verification",
                    },
                }
            )

    num_total = len(graded_numeric)
    num_answered = sum(
        1
        for r in graded_numeric
        if r["system_status"] in {"verified", "verified_with_caveats"}
    )
    num_refused = sum(
        1 for r in graded_numeric if r["system_status"] == "insufficient_evidence"
    )
    num_errors = sum(1 for r in graded_numeric if r["execution_status"] != "ok")
    num_exact = sum(
        1
        for r in graded_numeric
        if r["comparison"] and r["comparison"]["exact_numeric_match"]
    )
    num_tol = sum(
        1
        for r in graded_numeric
        if r["comparison"] and r["comparison"]["tolerance_numeric_match"]
    )
    num_exact_unit = sum(
        1
        for r in graded_numeric
        if r["comparison"] and r["comparison"]["exact_with_unit"]
    )
    num_tol_unit = sum(
        1
        for r in graded_numeric
        if r["comparison"] and r["comparison"]["tolerance_with_unit"]
    )
    unit_correct_when_answered = sum(
        1
        for r in graded_numeric
        if r["comparison"]
        and r["comparison"]["unit_match"]
        and r["comparison"]["currency_match"]
    )
    question_scale_exact_unit = sum(
        1
        for r in graded_numeric
        if r["question_scale_aware_comparison"]
        and r["question_scale_aware_comparison"]["exact_with_unit"]
    )
    question_scale_tol_unit = sum(
        1
        for r in graded_numeric
        if r["question_scale_aware_comparison"]
        and r["question_scale_aware_comparison"]["tolerance_with_unit"]
    )
    ratio_candidates = sum(r["explicit_ratio_unit_omitted"] for r in graded_numeric)
    ratio_exact = sum(
        1
        for r in graded_numeric
        if r["supplemental_ratio_comparison"]
        and r["supplemental_ratio_comparison"]["exact_with_unit"]
    )
    ratio_tol = sum(
        1
        for r in graded_numeric
        if r["supplemental_ratio_comparison"]
        and r["supplemental_ratio_comparison"]["tolerance_with_unit"]
    )
    magnitude_tol_unit = sum(
        1
        for r in graded_numeric
        if r["magnitude_and_sign_comparison"]
        and r["magnitude_and_sign_comparison"]["magnitude_tolerance_with_unit"]
    )
    magnitude_sign_match = sum(
        1
        for r in graded_numeric
        if r["magnitude_and_sign_comparison"]
        and r["magnitude_and_sign_comparison"]["magnitude_tolerance_with_unit"]
        and r["magnitude_and_sign_comparison"]["sign_match"]
    )

    total_questions = len(predictions_artifact["predictions"])
    total_answered = sum(
        1
        for p in predictions_artifact["predictions"]
        if p["execution_status"] == "ok"
        and (p.get("response") or {}).get("status")
        in {"verified", "verified_with_caveats"}
    )
    total_refused = sum(
        1
        for p in predictions_artifact["predictions"]
        if p["execution_status"] == "ok"
        and (p.get("response") or {}).get("status") == "insufficient_evidence"
    )
    total_errors = sum(
        1 for p in predictions_artifact["predictions"] if p["execution_status"] != "ok"
    )

    # All 28 held-out FinanceBench questions have gold answers & evidence annotations.
    correct_refusals = 0
    over_refusals = total_refused

    ingest_times = [
        r["ingestion_ms"]
        for r in predictions_artifact["ingestion"]
        if isinstance(r.get("ingestion_ms"), (int, float))
    ]
    query_times = [
        p["latency_ms"]
        for p in predictions_artifact["predictions"]
        if isinstance(p.get("latency_ms"), (int, float))
    ]
    total_predicted_pages = sum(
        len(r["predicted_pages_zero_idx"]) for r in citation_rows
    )

    return {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "split": predictions_artifact["split"],
        "split_label": predictions_artifact["split_label"],
        "integrity": predictions_artifact["integrity"],
        "config": predictions_artifact["config"],
        "numeric_summary": {
            "total_numeric_questions": num_total,
            "answered": num_answered,
            "refused": num_refused,
            "execution_errors": num_errors,
            "coverage": rate(num_answered, num_total),
            "exact_numeric_match": rate(num_exact, num_total),
            "exact_with_unit_and_currency": rate(num_exact_unit, num_total),
            "tolerance_numeric_match": rate(num_tol, num_total),
            "tolerance_with_unit_and_currency": rate(num_tol_unit, num_total),
            "unit_and_currency_correct_among_answered": rate(
                unit_correct_when_answered, num_answered
            ),
            "question_scale_aware_exact_with_unit_and_currency": rate(
                question_scale_exact_unit, num_total
            ),
            "question_scale_aware_tolerance_with_unit_and_currency": rate(
                question_scale_tol_unit, num_total
            ),
            "explicit_ratio_unit_omitted_candidates": ratio_candidates,
            "supplemental_ratio_exact_with_unit": rate(ratio_exact, ratio_candidates),
            "supplemental_ratio_tolerance_with_unit": rate(ratio_tol, ratio_candidates),
            "supplemental_ratio_caveat": (
                "Separate diagnostic on explicitly requested ratios with truly unitless "
                "gold answers only. Refusals remain in its denominator. No strict score, "
                "failure classification, percentage conversion or original gold is changed."
            ),
            "magnitude_tolerance_with_unit_and_currency": rate(
                magnitude_tol_unit, num_total
            ),
            "sign_match_among_magnitude_tolerance_matches": rate(
                magnitude_sign_match, magnitude_tol_unit
            ),
            "scale_and_sign_caveat": (
                "Raw published-gold comparisons use the declared grading policy. "
                "Question-scale-aware comparisons apply only an explicit USD "
                "thousand/million/billion scale stated in the question when the "
                "gold answer omits it. Magnitude-only agreement ignores sign and "
                "is reported separately; it is not counted as a full correct answer."
            ),
            "grading_policy": "strict-units-sign-v2",
            "tolerance_definition": {
                "sign_and_zero": "Same sign required; zero matches only zero",
                "relative_tolerance": "1% (0.01)",
                "percent_pp_absolute_tolerance": "0.05 percentage points",
                "exact_rounding_tolerance": "0.05% (0.0005) relative",
            },
        },
        "narrative_summary": {
            "total_narrative_questions": len(narrative_review),
            "status": "pending_human_review",
            "note": (
                "String similarity is NOT used as proof of correctness. "
                "Each narrative item requires manual rubric review."
            ),
        },
        "overall_coverage_and_refusal": {
            "total_questions": total_questions,
            "answered": total_answered,
            "answer_coverage": rate(total_answered, total_questions),
            "correct_refusals": correct_refusals,
            "over_refusals": over_refusals,
            "over_refusal_rate": rate(over_refusals, total_questions),
            "execution_errors": total_errors,
            "note": (
                "All held-out FinanceBench questions have annotated gold answers and "
                "evidence pages; refusals are counted as over-refusals."
            ),
        },
        "citation_summary": {
            "page_numbering": "zero-indexed physical PDF page index",
            "queries_with_citations": queries_with_citations,
            "total_citations": total_citations,
            "citations_with_valid_bbox": rate(citations_with_bbox, total_citations),
            "micro_page_precision": rate(cited_page_hits_total, total_predicted_pages),
            "micro_page_recall_vs_annotations": rate(
                gold_pages_recalled, gold_pages_total
            ),
            "queries_with_all_annotated_pages": rate(
                queries_with_full_page_recall, total_questions
            ),
            "caveat": (
                "Page recall measures agreement with FinanceBench's provided "
                "annotations (which may not exhaust every valid supporting page). "
                "Page agreement alone does not prove cell-level accuracy."
            ),
        },
        "failure_classification": dict(sorted(failure_counts.items())),
        "failure_taxonomy": {cat: taxonomy_counts[cat] for cat in TAXONOMY_CATEGORIES},
        "per_company": dict(sorted(per_company.items())),
        "per_category": dict(sorted(per_category.items())),
        "latency_and_resources": {
            "ingestion_count": len(ingest_times),
            "ingestion_total_ms": round(sum(ingest_times), 2),
            "ingestion_p50_ms": percentile(ingest_times, 0.50),
            "ingestion_p95_ms": percentile(ingest_times, 0.95),
            "ingestion_max_ms": round(max(ingest_times), 2) if ingest_times else None,
            "query_count": len(query_times),
            "query_total_ms": round(sum(query_times), 2),
            "query_p50_ms": percentile(query_times, 0.50),
            "query_p95_ms": percentile(query_times, 0.95),
            "query_max_ms": round(max(query_times), 2) if query_times else None,
            "peak_rss_mb": predictions_artifact.get("peak_rss_mb"),
            "pdf_manifest_counts": pdf_manifest.get("counts"),
            "missing_or_invalid_pdfs": [
                d["doc_name"] for d in pdf_map.values() if d.get("status") != "verified"
            ],
        },
        "graded_numeric": graded_numeric,
        "citation_rows": citation_rows,
        "narrative_review": narrative_review,
    }


def fmt_rate(r: dict) -> str:
    if not r["total"]:
        return "0/0 (n/a)"
    return f"{r['hits']}/{r['total']} ({r['pct']:.1f}%)"


def write_reports(report: dict, out_dir: Path, predictions_sha256: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    report["predictions_sha256"] = predictions_sha256

    def write_once(name: str, content: str) -> None:
        with (out_dir / name).open("x", encoding="utf-8") as target:
            target.write(content)

    write_once("summary.json", json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    write_once(
        "narrative-review.json",
        json.dumps(report["narrative_review"], indent=2, ensure_ascii=False) + "\n",
    )

    ns = report["numeric_summary"]
    ov = report["overall_coverage_and_refusal"]
    cs = report["citation_summary"]
    lr = report["latency_and_resources"]

    # numeric-report.md
    num_lines = [
        "# FinanceBench Phase 23B.1 — Numeric Scoring Report",
        "",
        f"- **Split**: {report['split_label']}",
        f"- **Application baseline**: `{report['integrity']['required_baseline_commit']}`",
        f"- **Predictions SHA-256**: `{predictions_sha256}`",
        f"- **Grading policy**: `{ns['grading_policy']}` (same sign; zero matches only zero)",
        "",
        "## Summary",
        "",
        f"- Numeric-only questions: **{ns['total_numeric_questions']}**",
        f"- Answer coverage (numeric): **{fmt_rate(ns['coverage'])}**",
        f"- Exact numeric match: **{fmt_rate(ns['exact_numeric_match'])}**",
        f"- Exact numeric + unit/currency match: **{fmt_rate(ns['exact_with_unit_and_currency'])}**",
        f"- Tolerance numeric match (<=1% rel / <=0.05 pp): **{fmt_rate(ns['tolerance_numeric_match'])}**",
        f"- Tolerance + unit/currency match: **{fmt_rate(ns['tolerance_with_unit_and_currency'])}**",
        f"- Unit & currency correct (among answered): **{fmt_rate(ns['unit_and_currency_correct_among_answered'])}**",
        f"- Question-scale-aware exact + unit/currency: **{fmt_rate(ns['question_scale_aware_exact_with_unit_and_currency'])}**",
        f"- Question-scale-aware tolerance + unit/currency: **{fmt_rate(ns['question_scale_aware_tolerance_with_unit_and_currency'])}**",
        f"- Explicit ratio / unlabeled gold candidates: **{ns['explicit_ratio_unit_omitted_candidates']}**",
        f"- Supplemental ratio exact with unit: **{fmt_rate(ns['supplemental_ratio_exact_with_unit'])}**",
        f"- Supplemental ratio tolerance with unit: **{fmt_rate(ns['supplemental_ratio_tolerance_with_unit'])}**",
        f"> {ns['supplemental_ratio_caveat']}",
        f"- Magnitude-only tolerance + unit/currency (sign ignored): **{fmt_rate(ns['magnitude_tolerance_with_unit_and_currency'])}**",
        f"- Sign match among magnitude matches: **{fmt_rate(ns['sign_match_among_magnitude_tolerance_matches'])}**",
        f"> {ns['scale_and_sign_caveat']}",
        f"- Overall coverage (all {ov['total_questions']} questions): **{fmt_rate(ov['answer_coverage'])}**",
        f"- Correct refusals: **{ov['correct_refusals']}** | Over-refusals: **{ov['over_refusals']}** ({fmt_rate(ov['over_refusal_rate'])})",
        f"- Execution errors: **{ov['execution_errors']}**",
        "",
        "## Per-Company Breakdown",
        "",
        "| Company | Total | Numeric | Exact | Tol | Tol+Unit | Answered | Refused | Errors | Narrative |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for company, b in report["per_company"].items():
        num_lines.append(
            f"| {company} | {b['total']} | {b['numeric_total']} | {b['numeric_exact']} | "
            f"{b['numeric_tol']} | {b['numeric_tol_unit']} | {b['answered']} | "
            f"{b['refused']} | {b['errors']} | {b['narrative_total']} |"
        )
    num_lines += [
        "",
        "## Per-Category Breakdown",
        "",
        "| Category | Total | Numeric | Exact | Tol | Tol+Unit | Answered | Refused | Errors | Narrative |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for cat, b in report["per_category"].items():
        num_lines.append(
            f"| {cat} | {b['total']} | {b['numeric_total']} | {b['numeric_exact']} | "
            f"{b['numeric_tol']} | {b['numeric_tol_unit']} | {b['answered']} | "
            f"{b['refused']} | {b['errors']} | {b['narrative_total']} |"
        )
    num_lines += [
        "",
        "## Per-Question Numeric Results",
        "",
        "| ID | Company | Doc | Gold | Status | System | Outcome |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in report["graded_numeric"]:
        sys_val = (r["system_answer"] or "").replace("|", "\\|").replace("\n", " ")[:80]
        gold_val = r["gold_answer"].replace("|", "\\|")
        num_lines.append(
            f"| `{r['financebench_id']}` | {r['company']} | `{r['doc_name']}` | "
            f"{gold_val} | {r['system_status'] or r['execution_status']} | {sys_val} | `{r['failure_category']}` |"
        )
    write_once("numeric-report.md", "\n".join(num_lines) + "\n")

    # citation-report.md
    cit_lines = [
        "# FinanceBench Phase 23B.1 — Citation Evaluation Report",
        "",
        f"- Page numbering: **{cs['page_numbering']}**",
        f"- Queries returning >=1 citation: **{cs['queries_with_citations']}**",
        f"- Total returned citations: **{cs['total_citations']}**",
        f"- Valid bounding boxes present: **{fmt_rate(cs['citations_with_valid_bbox'])}**",
        f"- Micro page precision: **{fmt_rate(cs['micro_page_precision'])}**",
        f"- Micro page recall (vs provided annotations): **{fmt_rate(cs['micro_page_recall_vs_annotations'])}**",
        f"- Queries matching all annotated pages: **{fmt_rate(cs['queries_with_all_annotated_pages'])}**",
        "",
        f"> {cs['caveat']}",
        "",
        "| ID | Doc | Status | Gold Pages (0-idx) | Pred Pages (0-idx) | Match | BBox |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in report["citation_rows"]:
        cit_lines.append(
            f"| `{row['financebench_id']}` | `{row['doc_name']}` | {row['status']} | "
            f"{row['gold_evidence_pages_zero_idx']} | {row['predicted_pages_zero_idx']} | "
            f"{row['matching_pages']} | {row['citations_with_valid_bbox']}/{row['citation_count']} |"
        )
    write_once("citation-report.md", "\n".join(cit_lines) + "\n")

    # narrative-review.md
    nar_lines = [
        "# FinanceBench Phase 23B.1 — Narrative Human-Review Sheet",
        "",
        f"- Questions requiring human review: **{len(report['narrative_review'])}**",
        "- String similarity is **not** used as proof of correctness.",
        "- Suggested rubric: `correctness` (`correct` / `partial` / `incorrect` / `appropriate_refusal` / `over_refusal`), `grounding` (`supported` / `unsupported` / `n/a`).",
        "",
    ]
    for idx, item in enumerate(report["narrative_review"], start=1):
        nar_lines += [
            f"## {idx}. `{item['financebench_id']}` — {item['company']} (`{item['doc_name']}`, {item['question_type']})",
            "",
            f"- **Question**: {item['question']}",
            f"- **Gold answer**: {item['gold_answer']}",
            f"- **Gold evidence pages (0-idx)**: {item['gold_evidence_pages_zero_idx']}",
            f"- **System status**: `{item['system_status'] or item['execution_status']}` (narrative_status: `{item['narrative_status']}`)",
            f"- **System answer**: {item['system_answer']}",
            f"- **Predicted pages (0-idx)**: {item['predicted_pages_zero_idx']}",
            "- **Human review**: correctness = `[ ]` | grounding = `[ ]` | notes = `needs human verification`",
            "",
        ]
    write_once("narrative-review.md", "\n".join(nar_lines) + "\n")

    # failure-report.md
    fail_lines = [
        "# FinanceBench Phase 23B.1 — Failure Classification Report",
        "",
        "## Six-Category Taxonomy",
        "",
        "| Taxonomy Category | Count |",
        "| --- | --- |",
    ]
    for cat, count in report["failure_taxonomy"].items():
        fail_lines.append(f"| {cat} | {count} |")
    fail_lines += [
        "",
        "## Granular Outcome Codes",
        "",
        "| Outcome Code | Count |",
        "| --- | --- |",
    ]
    for cat, count in report["failure_classification"].items():
        fail_lines.append(f"| `{cat}` | {count} |")
    fail_lines += ["", "## Detailed Misses & Refusals (Numeric)", ""]
    for r in report["graded_numeric"]:
        if r["failure_category"] == "correct":
            continue
        fail_lines.append(
            f"- **`{r['financebench_id']}`** (`{r['taxonomy_category']}` / `{r['failure_category']}`) — {r['company']} `{r['doc_name']}`: "
            f"gold={r['gold_answer']!r}, system={r['system_answer']!r}"
        )
    write_once("failure-report.md", "\n".join(fail_lines) + "\n")

    # latency-resources.md
    lat_lines = [
        "# FinanceBench Phase 23B.1 — Latency & Resource Measurements",
        "",
        f"- Ingestion count: **{lr['ingestion_count']}** (total: **{lr['ingestion_total_ms']} ms**, p50: **{lr['ingestion_p50_ms']} ms**, p95: **{lr['ingestion_p95_ms']} ms**, max: **{lr['ingestion_max_ms']} ms**)",
        f"- Query count: **{lr['query_count']}** (total: **{lr['query_total_ms']} ms**, p50: **{lr['query_p50_ms']} ms**, p95: **{lr['query_p95_ms']} ms**, max: **{lr['query_max_ms']} ms**)",
        f"- Peak RSS: **{lr['peak_rss_mb']} MiB**",
        f"- Missing/invalid PDFs: **{len(lr['missing_or_invalid_pdfs'])}** {lr['missing_or_invalid_pdfs']}",
    ]
    write_once("latency-resources.md", "\n".join(lat_lines) + "\n")


def main() -> None:
    base = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--predictions",
        type=Path,
        default=base / "results" / "held-out-predictions.json",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=base / "results" / "baseline-manifest.json",
    )
    parser.add_argument(
        "--pdf-manifest",
        type=Path,
        default=base / "results" / "held-out-pdf-manifest.json",
    )
    parser.add_argument(
        "--questions",
        type=Path,
        default=base / "private_data" / "financebench_open_source.jsonl",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=base / "results" / "phase23b1-held-out-report",
    )
    args = parser.parse_args()

    if args.output_dir.exists() and any(args.output_dir.iterdir()):
        parser.error(f"Output directory is non-empty (create-only): {args.output_dir}")

    pred_bytes = args.predictions.read_bytes()
    pred_artifact = json.loads(pred_bytes)
    manifest, pdf_manifest, raw, manifest_hash, pdf_hash, question_hash = (
        read_frozen_inputs(args.manifest, args.pdf_manifest, args.questions)
    )
    selected = load_blind_question_bytes(raw, manifest, pred_artifact["split"])
    verify_question_set(selected, manifest, pred_artifact["split"])
    verify_prediction_binding(
        pred_artifact, selected, manifest_hash, pdf_hash, question_hash
    )
    gold_rows = [
        json.loads(line)
        for line in raw.decode("utf-8-sig").splitlines()
        if line.strip()
    ]
    report = grade_predictions(pred_artifact, gold_rows, pdf_manifest)
    write_reports(report, args.output_dir, hashlib.sha256(pred_bytes).hexdigest())
    print(json.dumps(report["numeric_summary"], indent=2))
    print(json.dumps(report["citation_summary"], indent=2))
    print(json.dumps(report["failure_classification"], indent=2))
    print(f"Reports written to: {args.output_dir}")


if __name__ == "__main__":
    main()
