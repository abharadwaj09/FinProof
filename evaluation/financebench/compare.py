"""Compare three sealed, paired FinanceBench runs without exporting raw data."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from .grade import grade_predictions
from .integrity import (
    load_blind_question_bytes,
    read_frozen_inputs,
    verify_prediction_binding,
)

MODES = ("deterministic", "api-assisted", "hybrid")
VERIFIED = {"verified", "verified_with_caveats"}


def validate_arms(arms):
    if len(arms) != 3:
        raise ValueError("Exactly three arms required")
    baseline = arms[0]
    for mode, arm in zip(MODES, arms):
        if arm["config"]["provider_mode"] != mode:
            raise ValueError("Provider mode mismatch")
        for key in (
            "split",
            "integrity",
            "manifest_sha256",
            "pdf_manifest_sha256",
            "question_file_sha256",
        ):
            if arm[key] != baseline[key]:
                raise ValueError(f"Arms have different {key}")
        if arm["counts"]["documents_ready"] != arm["counts"]["documents"]:
            raise ValueError("Incomplete document ingestion")
        config = arm["config"]
        if config["dense_retrieval"] or config["reranking"]:
            raise ValueError("Retrieval configuration differs from protocol")
        usage = config["provider_usage"]
        if (
            usage["budget_rejections"]
            or usage.get("fatal_http_status")
            or usage.get("oversize_rejections")
        ):
            raise ValueError("Provider call budget exhausted")
        if mode == "deterministic":
            if (
                config["llm_provider"] != "none"
                or usage["attempts"]
                or usage["content_responses"]
            ):
                raise ValueError("Deterministic arm used provider")
        elif (
            config["llm_provider"] not in {"gemini", "groq"}
            or not config["llm_model"]
            or config["min_interval_seconds"] < 6.1
            or config["llm_routing"]
            != ("rules_first" if mode == "hybrid" else "api_first")
            or not usage["content_responses"]
        ):
            raise ValueError("Live provider response evidence or configuration missing")
    for key in (
        "llm_provider",
        "llm_model",
        "max_api_calls",
        "min_interval_seconds",
        "timeout_seconds",
    ):
        if arms[1]["config"][key] != arms[2]["config"][key]:
            raise ValueError(f"Live arms differ in {key}")


def summarize(report):
    numeric = report["numeric_summary"]
    wrong_verified = sum(
        row["system_status"] in VERIFIED
        and not (row["comparison"] or {}).get("tolerance_with_unit", False)
        for row in report["graded_numeric"]
    )
    return {
        "numeric_coverage": numeric["coverage"],
        "strict_numeric": numeric["tolerance_with_unit_and_currency"],
        "explicit_question_scale_numeric": numeric[
            "question_scale_aware_tolerance_with_unit_and_currency"
        ],
        "verified_numeric_not_strictly_correct": wrong_verified,
        "narrative_answered_pending_human_review": sum(
            row["system_status"] in VERIFIED for row in report["narrative_review"]
        ),
        "narrative_total": report["narrative_summary"]["total_narrative_questions"],
        "citations": report["citation_summary"],
        "overall": report["overall_coverage_and_refusal"],
        "provider_usage": report["config"]["provider_usage"],
        "latency_ms": {
            key: report["latency_and_resources"][key]
            for key in ("query_p50_ms", "query_p95_ms", "query_max_ms")
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "deterministic",
        "api-assisted",
        "hybrid",
        "manifest",
        "pdf-manifest",
        "questions",
        "output",
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output exists (create-only)")
    raw_arms = [getattr(args, mode.replace("-", "_")).read_bytes() for mode in MODES]
    arms = [json.loads(raw) for raw in raw_arms]
    validate_arms(arms)
    manifest, pdf_manifest, raw, mh, ph, qh = read_frozen_inputs(
        args.manifest, args.pdf_manifest, args.questions
    )
    selected = load_blind_question_bytes(raw, manifest, arms[0]["split"])
    for arm in arms:
        verify_prediction_binding(arm, selected, mh, ph, qh)
    gold = [
        json.loads(line)
        for line in raw.decode("utf-8-sig").splitlines()
        if line.strip()
    ]
    report = {
        "split": arms[0]["split"],
        "integrity": arms[0]["integrity"],
        "caveat": "Paired diagnostic, not a fresh blind benchmark. Narrative correctness requires human review. Provider errors and missing token metadata are reported; token totals are observed counts, not billed cost.",
        "arms": {
            mode: {
                "predictions_sha256": sha256(raw_arm).hexdigest(),
                **summarize(grade_predictions(arm, gold, pdf_manifest)),
            }
            for mode, raw_arm, arm in zip(MODES, raw_arms, arms)
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(report, target, indent=2)
        target.write("\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
