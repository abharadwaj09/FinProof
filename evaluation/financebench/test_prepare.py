from pathlib import Path

import pytest

from evaluation.financebench.prepare import build_manifest, read_jsonl


def question(qid="q1", company="Acme", doc="ACME_2024_10K", qtype="metrics-generated"):
    return {
        "financebench_id": qid,
        "company": company,
        "doc_name": doc,
        "question_type": qtype,
        "dataset_subset_label": "OPEN_SOURCE",
        "question": "What was revenue?",
        "answer": "$10.00",
        "evidence": [
            {
                "doc_name": doc,
                "evidence_page_num": 3,
                "evidence_text": "Revenue 10",
                "evidence_text_full_page": "Consolidated statement. Revenue 10.",
            }
        ],
    }


def document(name="ACME_2024_10K", company="Acme"):
    return {
        "doc_name": name,
        "company": company,
        "doc_type": "10k",
        "doc_period": 2024,
        "gics_sector": "Technology",
        "doc_link": "https://example.com/report.pdf",
    }


def manifest(questions, documents):
    return build_manifest(
        questions,
        documents,
        question_sha256="a" * 64,
        document_sha256="b" * 64,
        enforce_canonical=False,
    )


def test_manifest_uses_actual_pinned_evidence_doc_name_field():
    result = manifest([question()], [document()])

    assert result["counts"]["questions"] == 1
    assert result["counts"]["evidence_items"] == 1
    assert result["documents"][0]["evidence_page_indices"] == [3]
    assert result["schema_notes"]["evidence_document_key"] == (
        "doc_name (accepts evidence_doc_name alias)"
    )


def test_manifest_creates_issuer_disjoint_deterministic_split():
    questions = [
        question("q1", "Acme", "ACME_2024_10K"),
        question("q2", "Beta", "BETA_2024_10K"),
        question("q3", "Cobalt", "COBALT_2024_10K"),
        question("q4", "Delta", "DELTA_2024_10K"),
        question("q5", "Epsilon", "EPSILON_2024_10K"),
    ]
    documents = [
        document("ACME_2024_10K", "Acme"),
        document("BETA_2024_10K", "Beta"),
        document("COBALT_2024_10K", "Cobalt"),
        document("DELTA_2024_10K", "Delta"),
        document("EPSILON_2024_10K", "Epsilon"),
    ]

    first = manifest(questions, documents)
    second = manifest(questions, documents)
    dev = set(first["split"]["development"]["companies"])
    held_out = set(first["split"]["held_out"]["companies"])

    assert dev.isdisjoint(held_out)
    assert dev | held_out == {"Acme", "Beta", "Cobalt", "Delta", "Epsilon"}
    assert first["split"] == second["split"]


def test_manifest_rejects_evidence_page_mismatch():
    row = question()
    row["evidence"][0]["evidence_page_num"] = -1

    with pytest.raises(ValueError, match="zero-based non-negative integer"):
        manifest([row], [document()])


def test_manifest_rejects_evidence_from_different_document():
    row = question()
    row["evidence"][0]["doc_name"] = "OTHER_2024_10K"

    with pytest.raises(ValueError, match="does not match question document"):
        manifest([row], [document()])


def test_manifest_rejects_missing_document_metadata():
    with pytest.raises(ValueError, match="missing document metadata"):
        manifest([question()], [])


def test_read_jsonl_reports_line_number_for_invalid_json(tmp_path: Path):
    source = tmp_path / "bad.jsonl"
    source.write_text('{"ok": true}\nnot-json\n', encoding="utf-8")

    with pytest.raises(ValueError, match=r"bad.jsonl:2: invalid JSON"):
        read_jsonl(source)


def test_manifest_ignores_duplicate_metadata_for_unreferenced_document():
    unused_a = document("UNUSED_2023_10K", "Unused")
    unused_b = {**unused_a, "doc_period": 2022}
    result = manifest([question()], [document(), unused_a, unused_b])

    assert result["counts"]["unique_documents"] == 1
    assert [row["doc_name"] for row in result["documents"]] == ["ACME_2024_10K"]


def test_manifest_rejects_conflicting_metadata_for_referenced_document():
    conflicting = {**document(), "doc_link": "https://example.org/other.pdf"}

    with pytest.raises(ValueError, match="conflicting duplicate document metadata"):
        manifest([question()], [document(), conflicting])


def test_manifest_rejects_question_company_mismatching_document_metadata():
    with pytest.raises(ValueError, match="does not match document metadata company"):
        manifest([question(company="Wrong issuer")], [document(company="Acme")])
