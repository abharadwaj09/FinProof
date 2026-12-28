"""Sequentially download and validate FinanceBench source PDFs.

Writes a create-only checksum manifest recording source URL, final URL, HTTP
status, retrieval timestamp, SHA-256, PyMuPDF page count, and validation of
annotated zero-indexed evidence page indices. Never substitutes alternative
filings and never accepts HTML error pages as PDFs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymupdf

from .integrity import read_questions, verify_question_set

PDF_SIGNATURE = b"%PDF-"
UPSTREAM_PDF_BASE = (
    "https://raw.githubusercontent.com/patronus-ai/financebench/"
    "cc39aeb4afdf33909ee1412188bf89035950c2eb/pdfs"
)
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; FinProof-FinanceBench-Eval/1.0; "
    "+https://github.com/abharadwaj09/FinProof)"
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def select_documents(
    manifest: dict,
    question_rows: list[dict],
    split: str,
) -> list[dict]:
    doc_map = {doc["doc_name"]: doc for doc in manifest["documents"]}
    if split == "all":
        selected_names = sorted(doc_map, key=str.casefold)
    elif split in {"held_out", "development"}:
        qids = set(manifest["split"][split]["question_ids"])
        selected_names = sorted(
            {
                row["doc_name"]
                for row in question_rows
                if str(row["financebench_id"]) in qids
            },
            key=str.casefold,
        )
    else:
        raise ValueError(f"Unsupported split: {split!r}")
    return [doc_map[name] for name in selected_names]


def validate_pdf_file(path: Path, expected_pages: list[int]) -> dict:
    with path.open("rb") as source:
        header = source.read(5)
    if header != PDF_SIGNATURE:
        raise ValueError(f"Invalid PDF signature: {header!r}")
    file_sha = sha256_file(path)
    size_bytes = path.stat().st_size
    with pymupdf.open(path) as pdf:
        page_count = pdf.page_count
    if page_count <= 0:
        raise ValueError("PDF has zero pages")
    invalid_pages = [p for p in expected_pages if p < 0 or p >= page_count]
    return {
        "sha256": file_sha,
        "size_bytes": size_bytes,
        "page_count": page_count,
        "pdf_signature_valid": True,
        "pymupdf_open_ok": True,
        "expected_evidence_pages": expected_pages,
        "invalid_evidence_pages": invalid_pages,
        "evidence_pages_valid": len(invalid_pages) == 0,
    }


def _stream_pdf(
    client: httpx.Client,
    url: str,
    dest: Path,
    pdf_dir: Path,
    expected_pages: list[int],
) -> dict:
    part = dest.with_suffix(".pdf.part")
    attempt: dict = {
        "source_url": url,
        "final_url": None,
        "http_status": None,
        "content_type": None,
        "retrieval_date": datetime.now(UTC).isoformat(),
    }
    try:
        with client.stream("GET", url, follow_redirects=True) as response:
            attempt["http_status"] = response.status_code
            attempt["final_url"] = str(response.url)
            attempt["content_type"] = response.headers.get("content-type", "")
            if response.status_code != 200:
                attempt["status"] = "failed"
                attempt["error"] = f"HTTP {response.status_code}"
                return attempt
            first_chunk = b""
            pdf_dir.mkdir(parents=True, exist_ok=True)
            with part.open("wb") as out:
                for chunk in response.iter_bytes(chunk_size=65536):
                    if not chunk:
                        continue
                    if len(first_chunk) < 5:
                        first_chunk += chunk[: 5 - len(first_chunk)]
                    out.write(chunk)
        if first_chunk != PDF_SIGNATURE:
            part.unlink(missing_ok=True)
            attempt["status"] = "failed"
            attempt["pdf_signature_valid"] = False
            attempt["error"] = (
                f"Response does not begin with PDF signature (got {first_chunk!r}, "
                f"content-type={attempt['content_type']!r})"
            )
            return attempt
        part.replace(dest)
        check = validate_pdf_file(dest, expected_pages)
        attempt.update(check)
        attempt["cached"] = False
        attempt["status"] = (
            "verified" if check["evidence_pages_valid"] else "invalid_pages"
        )
        if not check["evidence_pages_valid"]:
            attempt["error"] = (
                f"Annotated evidence pages out of range for page_count={check['page_count']}: "
                f"{check['invalid_evidence_pages']}"
            )
        return attempt
    except (httpx.HTTPError, OSError, ValueError, RuntimeError) as exc:
        part.unlink(missing_ok=True)
        attempt["status"] = "failed"
        attempt["error"] = f"{type(exc).__name__}: {exc}"
        return attempt


def download_one(
    client: httpx.Client,
    doc: dict,
    pdf_dir: Path,
    *,
    force: bool = False,
    fallback_pinned_repo: bool = False,
) -> dict:
    name = doc["doc_name"]
    url = doc["doc_link"]
    if urlparse(url).scheme != "https":
        return {
            "doc_name": name,
            "company": doc["company"],
            "doc_type": doc["doc_type"],
            "source_origin": "metadata_doc_link",
            "source_url": url,
            "final_url": None,
            "http_status": None,
            "content_type": None,
            "retrieval_date": datetime.now(UTC).isoformat(),
            "status": "failed",
            "error": "Source URL is not HTTPS",
            "path": None,
        }

    dest = pdf_dir / f"{name}.pdf"
    expected_pages = list(doc["evidence_page_indices"])
    entry: dict = {
        "doc_name": name,
        "company": doc["company"],
        "doc_type": doc["doc_type"],
        "source_origin": "metadata_doc_link",
        "source_url": url,
        "final_url": None,
        "http_status": None,
        "content_type": None,
        "retrieval_date": datetime.now(UTC).isoformat(),
        "path": str(dest),
    }

    if dest.exists() and not force:
        try:
            check = validate_pdf_file(dest, expected_pages)
            entry.update(check)
            entry["cached"] = True
            entry["status"] = (
                "verified" if check["evidence_pages_valid"] else "invalid_pages"
            )
            if not check["evidence_pages_valid"]:
                entry["error"] = (
                    f"Annotated evidence pages out of range for page_count={check['page_count']}: "
                    f"{check['invalid_evidence_pages']}"
                )
            return entry
        except (OSError, ValueError, RuntimeError) as exc:
            entry["cache_error"] = str(exc)

    primary = _stream_pdf(client, url, dest, pdf_dir, expected_pages)
    entry.update(primary)
    if entry["status"] == "failed" and fallback_pinned_repo:
        fallback_url = f"{UPSTREAM_PDF_BASE}/{name}.pdf"
        fallback = _stream_pdf(client, fallback_url, dest, pdf_dir, expected_pages)
        entry["primary_attempt"] = {
            "source_url": url,
            "http_status": primary.get("http_status"),
            "content_type": primary.get("content_type"),
            "error": primary.get("error"),
        }
        entry.update(fallback)
        entry["source_origin"] = "pinned_upstream_repo"
    return entry


def main() -> None:
    base = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=base / "results" / "baseline-manifest.json",
    )
    parser.add_argument(
        "--questions",
        type=Path,
        default=base / "private_data" / "financebench_open_source.jsonl",
    )
    parser.add_argument(
        "--pdf-dir",
        type=Path,
        default=base / "private_data" / "pdfs",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=base / "results" / "held-out-pdf-manifest.json",
    )
    parser.add_argument(
        "--split",
        choices=("held_out", "development", "all"),
        default="held_out",
    )
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--fallback-pinned-repo",
        action="store_true",
        help=(
            "If the metadata doc_link fails, fetch the exact same <doc_name>.pdf "
            "from the pinned upstream patronus-ai/financebench repo and record "
            "both primary failure and pinned-repo provenance."
        ),
    )
    args = parser.parse_args()

    if args.output.exists():
        parser.error(f"Output already exists; choose a new path: {args.output}")

    manifest_bytes = args.manifest.read_bytes()
    manifest = json.loads(manifest_bytes)
    raw, _ = read_questions(args.questions, manifest)
    question_rows = [
        json.loads(line)
        for line in raw.decode("utf-8-sig").splitlines()
        if line.strip()
    ]
    verify_question_set(question_rows, manifest, "all")
    docs = select_documents(manifest, question_rows, args.split)

    results: list[dict] = []
    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/pdf,*/*;q=0.8"}
    with httpx.Client(headers=headers, timeout=args.timeout) as client:
        for index, doc in enumerate(docs):
            print(f"[{index + 1}/{len(docs)}] {doc['doc_name']} ({doc['company']})...")
            entry = download_one(
                client,
                doc,
                args.pdf_dir,
                force=args.force,
                fallback_pinned_repo=args.fallback_pinned_repo,
            )
            results.append(entry)
            status = entry["status"]
            pages = entry.get("page_count", "-")
            err = f" — {entry['error']}" if entry.get("error") else ""
            print(f"    -> {status} (pages={pages}){err}")
            if index + 1 < len(docs) and not entry.get("cached") and args.delay > 0:
                time.sleep(args.delay)

    verified = sum(1 for r in results if r["status"] == "verified")
    failed = sum(1 for r in results if r["status"] == "failed")
    invalid_pages = sum(1 for r in results if r["status"] == "invalid_pages")
    report = {
        "schema_version": 1,
        "split": args.split,
        "manifest_path": str(args.manifest),
        "manifest_sha256": sha256_bytes(manifest_bytes),
        "pdf_dir": str(args.pdf_dir),
        "generated_at": datetime.now(UTC).isoformat(),
        "counts": {
            "requested": len(results),
            "verified": verified,
            "failed": failed,
            "invalid_evidence_pages": invalid_pages,
        },
        "documents": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(report, target, indent=2, ensure_ascii=False)
        target.write("\n")
    print(json.dumps(report["counts"], indent=2))
    print(f"PDF manifest: {args.output}")
    if failed or invalid_pages:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
