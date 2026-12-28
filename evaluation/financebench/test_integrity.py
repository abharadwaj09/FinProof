import hashlib
import json

import pytest

from evaluation.financebench.integrity import (
    load_blind_question_bytes,
    read_frozen_inputs,
    verified_pdf_stream,
    verify_prediction_binding,
    verify_question_set,
)


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _inputs(tmp_path):
    row = {
        "financebench_id": "q1",
        "company": "Example",
        "doc_name": "example",
        "question_type": "metrics-generated",
        "question": "What is the value?",
        "answer": "private gold",
        "evidence": ["private evidence"],
    }
    questions = tmp_path / "question.jsonl"
    questions.write_bytes(json.dumps(row).encode() + b"\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "question_file_sha256": _hash(questions.read_bytes()),
                "split": {
                    "held_out": {"question_ids": ["q1"]},
                    "development": {"question_ids": []},
                },
            }
        )
    )
    pdf_manifest = tmp_path / "pdf-manifest.json"
    pdf_manifest.write_text(
        json.dumps(
            {
                "manifest_sha256": _hash(manifest.read_bytes()),
                "documents": [{"doc_name": "example"}],
            }
        )
    )
    return manifest, pdf_manifest, questions


def test_frozen_inputs_verify_and_blind_metadata_only(tmp_path):
    manifest, pdf_manifest, questions = _inputs(tmp_path)
    m, _, raw, mh, ph, qh = read_frozen_inputs(manifest, pdf_manifest, questions)
    selected = load_blind_question_bytes(raw, m, "held_out")
    verify_question_set(selected, m, "held_out")
    assert "answer" not in selected[0] and "evidence" not in selected[0]
    sealed = {
        "manifest_sha256": mh,
        "pdf_manifest_sha256": ph,
        "question_file_sha256": qh,
        "predictions": [{**selected[0], "execution_status": "ok"}],
    }
    verify_prediction_binding(sealed, selected, mh, ph, qh)
    # Historical sealed predictions already bind the question bytes via the manifest.
    del sealed["question_file_sha256"]
    verify_prediction_binding(sealed, selected, mh, ph, qh)


@pytest.mark.parametrize("changed", ["questions", "manifest", "pdf_manifest"])
def test_frozen_input_tampering_rejected(tmp_path, changed):
    manifest, pdf_manifest, questions = _inputs(tmp_path)
    if changed == "questions":
        questions.write_bytes(questions.read_bytes() + b"\n")
    elif changed == "manifest":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    else:
        data = json.loads(pdf_manifest.read_bytes())
        data["documents"] *= 2
        pdf_manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        read_frozen_inputs(manifest, pdf_manifest, questions)


@pytest.mark.parametrize(
    "attack", ["omit", "duplicate", "metadata", "hash", "pdf_hash"]
)
def test_grading_rejects_unbound_or_incomplete_predictions(tmp_path, attack):
    manifest, pdf_manifest, questions = _inputs(tmp_path)
    m, _, raw, mh, ph, qh = read_frozen_inputs(manifest, pdf_manifest, questions)
    selected = load_blind_question_bytes(raw, m, "held_out")
    sealed = {
        "manifest_sha256": mh,
        "pdf_manifest_sha256": ph,
        "question_file_sha256": qh,
        "predictions": [dict(selected[0])],
    }
    if attack == "omit":
        sealed["predictions"].clear()
    elif attack == "duplicate":
        sealed["predictions"] *= 2
    elif attack == "metadata":
        sealed["predictions"][0]["question"] = "Changed"
    elif attack == "hash":
        sealed["question_file_sha256"] = "forged"
    else:
        sealed["pdf_manifest_sha256"] = "forged"
    with pytest.raises(ValueError):
        verify_prediction_binding(sealed, selected, mh, ph, qh)


def test_question_set_rejects_missing_or_duplicate_ids(tmp_path):
    manifest, pdf_manifest, questions = _inputs(tmp_path)
    m, _, raw, *_ = read_frozen_inputs(manifest, pdf_manifest, questions)
    rows = load_blind_question_bytes(raw, m, "held_out")
    with pytest.raises(ValueError):
        verify_question_set([], m, "held_out")
    with pytest.raises(ValueError):
        verify_question_set(rows * 2, m, "held_out")


def test_pdf_stream_hashes_exact_upload_bytes(tmp_path):
    path = tmp_path / "doc.pdf"
    raw = b"%PDF-1.7\noriginal"
    path.write_bytes(raw)
    entry = {"sha256": _hash(raw), "size_bytes": len(raw)}
    with verified_pdf_stream(path, entry) as handle:
        assert handle.read() == raw
    path.write_bytes(b"%PDF-1.7\nmodified")
    with pytest.raises(ValueError, match="SHA-256"), verified_pdf_stream(path, entry):
        pytest.fail("Unverified bytes reached the upload context")


def test_pdf_stream_rejects_missing_hash_size_or_signature(tmp_path):
    path = tmp_path / "doc.pdf"
    raw = b"<html>not a PDF"
    path.write_bytes(raw)
    for entry in ({}, {"sha256": _hash(raw), "size_bytes": len(raw)}):
        with pytest.raises(ValueError), verified_pdf_stream(path, entry):
            pytest.fail("Invalid bytes reached upload")
