"""Validate the pinned public FinanceBench sample and write a create-only manifest.

Raw FinanceBench data and PDFs are supplied locally and are never committed.
The manifest records hashes, document links, evidence page indices and an
issuer-disjoint deterministic split, but never copies gold answers into the
FinProof application or result manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

UPSTREAM_REPOSITORY = "https://github.com/patronus-ai/financebench"
UPSTREAM_COMMIT = "cc39aeb4afdf33909ee1412188bf89035950c2eb"
SPLIT_SEED = "finproof-financebench-v1"
QUESTION_TYPES = ("metrics-generated", "domain-relevant", "novel-generated")
EXPECTED = {
    "questions": 150,
    "documents": 84,
    "companies": 32,
    "evidence_items": 189,
    "question_types": {
        "metrics-generated": 50,
        "domain-relevant": 50,
        "novel-generated": 50,
    },
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8-sig") as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise TypeError(f"{path}:{line_number}: expected a JSON object")
            rows.append(row)
    if not rows:
        raise ValueError(f"{path}: no JSONL records found")
    return rows


def _issuer_split(companies: set[str]) -> tuple[list[str], list[str]]:
    """Stable 80/20 company split; no issuer can occur in both partitions."""
    ranked = sorted(
        companies,
        key=lambda name: hashlib.sha256(
            f"{SPLIT_SEED}:{name.casefold()}".encode()
        ).digest(),
    )
    test_count = max(1, math.ceil(len(ranked) * 0.20))
    test = sorted(ranked[:test_count], key=str.casefold)
    development = sorted(ranked[test_count:], key=str.casefold)
    return development, test


def build_manifest(
    question_rows: list[dict],
    document_rows: list[dict],
    *,
    question_sha256: str,
    document_sha256: str,
    enforce_canonical: bool = True,
) -> dict:
    errors: list[str] = []
    question_doc_names = {
        row.get("doc_name")
        for row in question_rows
        if isinstance(row.get("doc_name"), str)
    }
    document_groups: dict[str, list[dict]] = defaultdict(list)
    for index, row in enumerate(document_rows, start=1):
        name = row.get("doc_name")
        if not isinstance(name, str) or not name:
            errors.append(f"document metadata row {index}: missing doc_name")
            continue
        document_groups[name].append(row)
        link = row.get("doc_link")
        if not isinstance(link, str) or urlparse(link).scheme != "https":
            errors.append(f"{name}: doc_link must be an HTTPS URL")
        if not row.get("company") or not row.get("doc_type"):
            errors.append(f"{name}: missing company or doc_type")

    document_map: dict[str, dict] = {}
    for name in question_doc_names:
        candidates = document_groups.get(name, [])
        if not candidates:
            errors.append(f"missing document metadata for {name}")
            continue
        signatures = {json.dumps(row, sort_keys=True) for row in candidates}
        if len(signatures) > 1:
            errors.append(
                f"conflicting duplicate document metadata for referenced document: {name}"
            )
            continue
        document_map[name] = candidates[0]

    question_ids: set[str] = set()
    question_counts: Counter[str] = Counter()
    question_docs: Counter[str] = Counter()
    question_companies: set[str] = set()
    evidence_pages: dict[str, set[int]] = defaultdict(set)
    evidence_count = 0
    doc_questions: dict[str, list[str]] = defaultdict(list)

    for index, row in enumerate(question_rows, start=1):
        qid = str(row.get("financebench_id", ""))
        if not qid:
            errors.append(f"question row {index}: missing financebench_id")
        elif qid in question_ids:
            errors.append(f"duplicate question ID: {qid}")
        question_ids.add(qid)

        qtype = row.get("question_type")
        if qtype not in QUESTION_TYPES:
            errors.append(f"{qid}: unsupported question_type {qtype!r}")
        else:
            question_counts[qtype] += 1

        if row.get("dataset_subset_label") != "OPEN_SOURCE":
            errors.append(f"{qid}: sample row is not labelled OPEN_SOURCE")
        if not row.get("question") or not row.get("answer"):
            errors.append(f"{qid}: missing question or gold answer")

        doc_name = row.get("doc_name")
        company = row.get("company")
        if not isinstance(doc_name, str) or doc_name not in document_map:
            errors.append(f"{qid}: missing document metadata for {doc_name!r}")
        if not isinstance(company, str) or not company:
            errors.append(f"{qid}: missing company")
        else:
            question_companies.add(company)
            metadata = document_map.get(doc_name) if isinstance(doc_name, str) else None
            if metadata and metadata.get("company") != company:
                errors.append(
                    f"{qid}: question company {company!r} does not match "
                    f"document metadata company {metadata.get('company')!r}"
                )
        if isinstance(doc_name, str):
            question_docs[doc_name] += 1
            doc_questions[doc_name].append(qid)

        evidence = row.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"{qid}: evidence must be a non-empty list")
            continue
        for evidence_index, item in enumerate(evidence, start=1):
            evidence_count += 1
            if not isinstance(item, dict):
                errors.append(f"{qid}: evidence item {evidence_index} is not an object")
                continue
            # The pinned JSONL uses evidence.doc_name; the upstream README
            # documents evidence_doc_name. Accept both, but require agreement.
            evidence_doc = item.get("doc_name") or item.get("evidence_doc_name")
            if evidence_doc != doc_name:
                errors.append(
                    f"{qid}: evidence document {evidence_doc!r} "
                    f"does not match question document {doc_name!r}"
                )
            page = item.get("evidence_page_num")
            if isinstance(page, bool) or not isinstance(page, int) or page < 0:
                errors.append(
                    f"{qid}: evidence page must be a zero-based non-negative integer"
                )
            elif isinstance(doc_name, str):
                evidence_pages[doc_name].add(page)
            if not item.get("evidence_text") or not item.get("evidence_text_full_page"):
                errors.append(f"{qid}: evidence text/full-page text is missing")

    missing_docs = sorted(set(question_docs) - set(document_map))
    if missing_docs:
        errors.append(f"missing metadata for {len(missing_docs)} question documents")

    if enforce_canonical:
        actual = {
            "questions": len(question_rows),
            "documents": len(question_docs),
            "companies": len(question_companies),
            "evidence_items": evidence_count,
            "question_types": {k: question_counts[k] for k in QUESTION_TYPES},
        }
        if actual != EXPECTED:
            errors.append(
                "pinned FinanceBench sample counts changed: "
                + json.dumps(actual, sort_keys=True)
            )

    if errors:
        raise ValueError("FinanceBench validation failed:\n- " + "\n- ".join(errors))

    _, test_companies = _issuer_split(question_companies)
    test_company_set = set(test_companies)
    development_questions = [
        row for row in question_rows if row.get("company") not in test_company_set
    ]
    test_questions = [
        row for row in question_rows if row.get("company") in test_company_set
    ]

    documents = []
    for name in sorted(question_docs, key=str.casefold):
        metadata = document_map[name]
        documents.append(
            {
                "doc_name": name,
                "company": metadata["company"],
                "doc_type": metadata["doc_type"],
                "doc_period": metadata.get("doc_period"),
                "gics_sector": metadata.get("gics_sector"),
                "doc_link": metadata["doc_link"],
                "question_count": question_docs[name],
                "evidence_page_indices": sorted(evidence_pages[name]),
            }
        )

    def partition_summary(rows: list[dict]) -> dict:
        types = Counter(row["question_type"] for row in rows)
        return {
            "questions": len(rows),
            "companies": sorted({row["company"] for row in rows}, key=str.casefold),
            "company_count": len({row["company"] for row in rows}),
            "document_count": len({row["doc_name"] for row in rows}),
            "question_types": {k: types[k] for k in QUESTION_TYPES},
            "question_ids": [str(row["financebench_id"]) for row in rows],
        }

    doc_type_counts = Counter(
        str(document_map[name]["doc_type"]).lower() for name in question_docs
    )
    return {
        "schema_version": 1,
        "dataset": "Patronus AI FinanceBench open-source sample",
        "upstream_repository": UPSTREAM_REPOSITORY,
        "upstream_commit": UPSTREAM_COMMIT,
        "question_file_sha256": question_sha256,
        "document_information_file_sha256": document_sha256,
        "counts": {
            "questions": len(question_rows),
            "unique_documents": len(question_docs),
            "unique_companies": len(question_companies),
            "evidence_items": evidence_count,
            "question_types": {k: question_counts[k] for k in QUESTION_TYPES},
            "question_document_types": dict(sorted(doc_type_counts.items())),
        },
        "schema_notes": {
            "evidence_document_key": "doc_name (accepts evidence_doc_name alias)",
            "document_sector_key": "gics_sector",
            "evidence_page_numbering": "zero-indexed physical PDF page index",
        },
        "split": {
            "strategy": "issuer-disjoint SHA-256 ranking; first ceil(20% of issuers) held out",
            "seed": SPLIT_SEED,
            "development": partition_summary(development_questions),
            "held_out": partition_summary(test_questions),
            "public_data_warning": (
                "This is a public, pre-registered holdout, not a secret or blind test set."
            ),
        },
        "documents": documents,
        "license_note": (
            "Upstream describes the 150-row sample as open-source, but the pinned "
            "GitHub repository has no declared license metadata or LICENSE file. "
            "Do not redistribute raw data or PDFs without confirming rights."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    private = Path(__file__).resolve().parent / "private_data"
    parser.add_argument(
        "--questions",
        type=Path,
        default=private / "financebench_open_source.jsonl",
    )
    parser.add_argument(
        "--documents",
        type=Path,
        default=private / "financebench_document_information.jsonl",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "results" / "baseline-manifest.json",
    )
    parser.add_argument(
        "--allow-noncanonical",
        action="store_true",
        help="Allow small fixture datasets; never use this for the official baseline.",
    )
    args = parser.parse_args()

    if args.output.exists():
        parser.error(f"Output already exists; choose a new path: {args.output}")
    questions = read_jsonl(args.questions)
    documents = read_jsonl(args.documents)
    manifest = build_manifest(
        questions,
        documents,
        question_sha256=sha256_file(args.questions),
        document_sha256=sha256_file(args.documents),
        enforce_canonical=not args.allow_noncanonical,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(manifest, target, indent=2, ensure_ascii=False)
        target.write("\n")
    print(json.dumps(manifest["counts"], indent=2))
    print(f"Development questions: {manifest['split']['development']['questions']}")
    print(f"Held-out questions: {manifest['split']['held_out']['questions']}")
    print(f"Manifest: {args.output}")


if __name__ == "__main__":
    main()
