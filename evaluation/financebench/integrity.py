"""Bind benchmark input bytes to their frozen manifests before use."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import SpooledTemporaryFile


def read_questions(path: Path, manifest: dict) -> tuple[bytes, str]:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != manifest.get("question_file_sha256"):
        raise ValueError("Question file SHA-256 does not match the frozen manifest")
    return raw, digest


def read_frozen_inputs(manifest_path: Path, pdf_manifest_path: Path, questions: Path):
    manifest_bytes = manifest_path.read_bytes()
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes)
    pdf_bytes = pdf_manifest_path.read_bytes()
    pdf_hash = hashlib.sha256(pdf_bytes).hexdigest()
    pdf_manifest = json.loads(pdf_bytes)
    if pdf_manifest.get("manifest_sha256") != manifest_hash:
        raise ValueError("PDF manifest is not bound to the frozen question manifest")
    documents = pdf_manifest["documents"]
    if len({entry["doc_name"] for entry in documents}) != len(documents):
        raise ValueError("Duplicate document names in PDF manifest")
    raw, question_hash = read_questions(questions, manifest)
    return manifest, pdf_manifest, raw, manifest_hash, pdf_hash, question_hash


def verify_question_set(rows: list[dict], manifest: dict, split: str) -> None:
    splits = ("development", "held_out") if split == "all" else (split,)
    expected = [
        str(qid) for name in splits for qid in manifest["split"][name]["question_ids"]
    ]
    actual = [str(row["financebench_id"]) for row in rows]
    if (
        len(set(expected)) != len(expected)
        or len(set(actual)) != len(actual)
        or set(expected) != set(actual)
    ):
        raise ValueError("Question IDs do not exactly match the frozen split")


def verify_prediction_binding(
    predictions: dict,
    selected_questions: list[dict],
    manifest_hash: str,
    pdf_hash: str,
    question_hash: str,
) -> None:
    if predictions.get("manifest_sha256") != manifest_hash:
        raise ValueError("Predictions reference a different frozen manifest")
    if predictions.get("pdf_manifest_sha256") != pdf_hash:
        raise ValueError("Predictions reference a different PDF manifest")
    # Legacy sealed artifacts did not include the redundant question-file
    # hash. Their original manifest already binds the same exact bytes.
    if predictions.get("question_file_sha256", question_hash) != question_hash:
        raise ValueError("Predictions reference a different question file")
    expected = {row["financebench_id"]: row for row in selected_questions}
    seen = set()
    for row in predictions["predictions"]:
        qid = row.get("financebench_id")
        if qid in seen or qid not in expected:
            raise ValueError("Duplicate or unexpected prediction question ID")
        seen.add(qid)
        if any(row.get(key) != value for key, value in expected[qid].items()):
            raise ValueError("Prediction question metadata differs from frozen input")
    if seen != set(expected):
        raise ValueError("Predictions omit questions from the frozen split")


@contextmanager
def verified_pdf_stream(path: Path, entry: dict):
    """Upload the exact bytes hashed here, never a reopened mutable path."""
    expected_size = entry.get("size_bytes")
    expected_hash = entry.get("sha256")
    if type(expected_size) is not int or expected_size <= 0 or not expected_hash:
        raise ValueError("PDF manifest is missing byte size or SHA-256")
    digest = hashlib.sha256()
    size = 0
    with (
        path.open("rb") as source,
        SpooledTemporaryFile(max_size=8 * 1024 * 1024) as sealed,
    ):
        header = source.read(5)
        if header != b"%PDF-":
            raise ValueError("PDF signature does not match verified input")
        source.seek(0)
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            size += len(chunk)
            if size > expected_size:
                raise ValueError("PDF byte size differs from verified manifest")
            digest.update(chunk)
            sealed.write(chunk)
        if size != expected_size or digest.hexdigest() != expected_hash:
            raise ValueError("PDF SHA-256 or byte size differs from verified manifest")
        sealed.seek(0)
        yield sealed


def load_blind_question_bytes(raw: bytes, manifest: dict, split: str) -> list[dict]:
    if split == "all":
        allowed_ids = None
    else:
        allowed_ids = set(manifest["split"][split]["question_ids"])
    selected: list[dict] = []
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        qid = str(row["financebench_id"])
        if allowed_ids is not None and qid not in allowed_ids:
            continue
        # Explicitly copy only non-gold fields.
        selected.append(
            {
                "financebench_id": qid,
                "company": row["company"],
                "doc_name": row["doc_name"],
                "question_type": row["question_type"],
                "question": row["question"],
            }
        )
    return selected
