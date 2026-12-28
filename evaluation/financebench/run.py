"""Run FinanceBench PDF-backed evaluation against the real FinProof FastAPI app.

Strictly blind to gold answers: only uploads verified PDFs via POST /documents
and sends raw question text via POST /ask against a disposable SQLite stack
with explicit provider routing, dense retrieval disabled, and reranking disabled.
The default is deterministic; live modes require a securely injected key.
Seals raw predictions in a create-only artifact before offline grading.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from fastapi.testclient import TestClient

from .integrity import (
    load_blind_question_bytes,
    read_frozen_inputs,
    verified_pdf_stream,
    verify_question_set,
)

BASELINE_COMMIT = "1cc29fcbfdcd1fae6cf91ade9a84c4bde7500e83"
REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"


def sha256_file(path: Path) -> str:
    digest = hashlib_sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hashlib_sha256():
    return sha256()


def peak_rss_mb() -> float | None:
    """Return peak resident set size in MiB using only the stdlib."""
    if sys.platform == "win32":

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.wintypes.DWORD),
                ("PageFaultCount", ctypes.wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(ProcessMemoryCounters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            ctypes.wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = ctypes.wintypes.BOOL
        ok = psapi.GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        if ok:
            return round(counters.PeakWorkingSetSize / (1024 * 1024), 2)
        return None
    import resource

    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
    return round(usage / divisor, 2)


def verify_baseline_integrity(*, require_backend_match: bool = True) -> dict:
    """Verify the pinned baseline is available and identify the evaluated code.

    The default mode is strict and only accepts the original application baseline.
    Candidate evaluations may opt out of exact backend identity, but their source
    delta is recorded so post-baseline results cannot be mislabeled as baseline.
    """
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    baseline = subprocess.run(
        ["git", "rev-parse", "--verify", f"{BASELINE_COMMIT}^{{commit}}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if baseline.returncode != 0 or baseline.stdout.strip() != BASELINE_COMMIT:
        raise RuntimeError(
            f"Pinned baseline commit {BASELINE_COMMIT} is unavailable; "
            "fetch the full Git history before running FinanceBench."
        )
    diff = subprocess.run(
        ["git", "diff", "--no-ext-diff", BASELINE_COMMIT, head, "--", "backend/app"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", "backend/app"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    if dirty.strip():
        raise RuntimeError(
            "backend/app contains uncommitted changes; commit or discard them "
            "before running a reproducible FinanceBench evaluation."
        )
    matches = not diff.strip()
    if require_backend_match and not matches:
        raise RuntimeError(
            f"backend/app differs from required baseline {BASELINE_COMMIT}! "
            "Use --allow-backend-changes only for a separately labeled "
            "post-baseline candidate evaluation."
        )
    return {
        "required_baseline_commit": BASELINE_COMMIT,
        "head_commit": head,
        "backend_app_matches_baseline": matches,
        "evaluation_mode": "baseline" if matches else "post_baseline_candidate",
        "backend_app_diff_sha256": sha256(diff.encode("utf-8")).hexdigest()
        if diff
        else None,
    }


def load_blind_questions(
    questions_path: Path,
    manifest: dict,
    split: str,
) -> list[dict]:
    """Load ONLY question metadata and text; never touch gold answers or evidence."""
    return load_blind_question_bytes(questions_path.read_bytes(), manifest, split)


def evaluation_config(mode: str, max_api_calls: int) -> tuple[dict, dict]:
    if mode not in {"deterministic", "api-assisted", "hybrid"}:
        raise ValueError("Unknown evaluation mode")
    if type(max_api_calls) is not int or not 1 <= max_api_calls <= 200:
        raise ValueError("API call cap must be between 1 and 200")
    live = mode != "deterministic"
    provider = os.getenv("LLM_PROVIDER", "").lower() if live else "none"
    model = os.getenv("LLM_MODEL", "") if live else ""
    key = os.getenv("LLM_API_KEY", "") if live else ""
    if live and (
        not (
            (provider == "gemini" and re.fullmatch(r"gemini-[a-zA-Z0-9_.-]+", model))
            or (provider == "groq" and model == "openai/gpt-oss-120b")
        )
        or not key.strip()
    ):
        raise ValueError(
            "Live evaluation requires LLM_PROVIDER=gemini or groq, a supported LLM_MODEL and a securely injected LLM_API_KEY"
        )
    if provider == "groq" and max_api_calls > 40:
        raise ValueError("Groq evaluation permits at most 40 calls per arm")
    interval = float(os.getenv("LLM_MIN_INTERVAL_SECONDS", "6.1")) if live else 0.0
    timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "8")) if live else 8.0
    if not (
        math.isfinite(interval)
        and (6.1 if live else 0) <= interval <= 60
        and math.isfinite(timeout)
        and 1 <= timeout <= 60
    ):
        raise ValueError("Invalid provider interval or timeout")
    routing = "rules_first" if mode == "hybrid" else "api_first"
    env = {
        "LLM_PROVIDER": provider,
        "LLM_MODEL": model,
        "LLM_API_KEY": key,
        "LLM_ROUTING": routing,
        "LLM_MIN_INTERVAL_SECONDS": str(interval),
        "LLM_TIMEOUT_SECONDS": str(timeout),
    }
    config = {
        "provider_mode": mode,
        "llm_provider": provider,
        "llm_model": model,
        "llm_routing": routing,
        "max_api_calls": max_api_calls if live else 0,
        "min_interval_seconds": interval,
        "timeout_seconds": timeout,
    }
    return env, config


def run_evaluation(
    questions: list[dict],
    pdf_manifest: dict,
    *,
    poll_timeout_s: float = 180.0,
    mode: str = "deterministic",
    max_api_calls: int = 40,
) -> dict:
    provider_env, provider_config = evaluation_config(mode, max_api_calls)
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    pdf_map = {doc["doc_name"]: doc for doc in pdf_manifest["documents"]}
    by_doc: dict[str, list[dict]] = {}
    for q in questions:
        by_doc.setdefault(q["doc_name"], []).append(q)

    with tempfile.TemporaryDirectory(prefix="finproof-fb-") as tmp_root:
        tmp = Path(tmp_root)
        db_path = tmp / "financebench.db"
        upload_dir = tmp / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)

        env_overrides = {
            "STORAGE_BACKEND": "local",
            "SEED_ON_START": "false",
            "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
            "UPLOAD_DIR": str(upload_dir),
            **provider_env,
            "GEMINI_API_KEY": "",
            "OPENAI_API_KEY": "",
            "ENABLE_DENSE_RETRIEVAL": "false",
            "ENABLE_RERANKING": "false",
            "ALLOWED_ORIGINS": "http://localhost:3000,http://127.0.0.1:3000",
        }
        old_env = {k: os.environ.get(k) for k in env_overrides}
        os.environ.update(env_overrides)
        try:
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=BACKEND_DIR,
                check=True,
                env=os.environ.copy(),
            )
            from app.main import create_app
            from app.question_parser.llm import reset_circuit_breaker
            from app.question_parser.llm_usage import capture_provider_usage

            reset_circuit_breaker()

            ingestion_records: list[dict] = []
            predictions: list[dict] = []

            app = create_app()
            with (
                capture_provider_usage(
                    provider_config["max_api_calls"],
                    max(6.1, provider_config["min_interval_seconds"]),
                ) as usage,
                TestClient(app) as client,
            ):
                for doc_index, doc_name in enumerate(sorted(by_doc, key=str.casefold)):
                    doc_questions = by_doc[doc_name]
                    pdf_info = pdf_map.get(doc_name)
                    session_id = f"fb-{doc_index:03d}"
                    headers = {"X-Session-Id": session_id}

                    print(
                        f"[{doc_index + 1}/{len(by_doc)}] Ingesting {doc_name} "
                        f"({len(doc_questions)} questions)..."
                    )

                    if (
                        not pdf_info
                        or pdf_info.get("status") != "verified"
                        or not pdf_info.get("path")
                        or not Path(pdf_info["path"]).exists()
                    ):
                        reason = (
                            pdf_info.get("error")
                            if pdf_info
                            else "Missing from PDF manifest"
                        ) or "PDF unavailable or invalid"
                        ingestion_records.append(
                            {
                                "doc_name": doc_name,
                                "company": doc_questions[0]["company"],
                                "session_id": session_id,
                                "status": "missing_pdf",
                                "error": reason,
                                "ingestion_ms": None,
                                "document_id": None,
                            }
                        )
                        for q in doc_questions:
                            predictions.append(
                                {
                                    **q,
                                    "session_id": session_id,
                                    "document_id": None,
                                    "execution_status": "missing_pdf",
                                    "error": reason,
                                    "http_status": None,
                                    "latency_ms": None,
                                    "response": None,
                                }
                            )
                        continue

                    pdf_path = Path(pdf_info["path"])
                    t0 = time.perf_counter()
                    document_id: str | None = None
                    ingest_status = "failed"
                    ingest_error: str | None = None
                    http_status: int | None = None
                    try:
                        with verified_pdf_stream(pdf_path, pdf_info) as handle:
                            resp = client.post(
                                "/documents",
                                headers=headers,
                                files={
                                    "file": (
                                        f"{doc_name}.pdf",
                                        handle,
                                        "application/pdf",
                                    )
                                },
                            )
                        http_status = resp.status_code
                        if resp.status_code not in {200, 202}:
                            ingest_error = f"POST /documents HTTP {resp.status_code}: {resp.text[:300]}"
                        else:
                            payload = resp.json()
                            document_id = payload["document_id"]
                            deadline = time.monotonic() + poll_timeout_s
                            while time.monotonic() < deadline:
                                st = client.get(
                                    f"/documents/{document_id}/status",
                                    headers=headers,
                                )
                                if st.status_code != 200:
                                    ingest_error = (
                                        f"status HTTP {st.status_code}: {st.text[:200]}"
                                    )
                                    break
                                stage_data = st.json()
                                stage = stage_data.get("stage")
                                if stage == "ready":
                                    ingest_status = "ready"
                                    break
                                if stage == "failed":
                                    ingest_error = stage_data.get("error") or "failed"
                                    break
                                time.sleep(0.25)
                            else:
                                ingest_error = f"Timed out after {poll_timeout_s}s"
                    except Exception as exc:  # noqa: BLE001
                        ingest_error = f"{type(exc).__name__}: {exc}"

                    ingestion_ms = round((time.perf_counter() - t0) * 1000, 2)
                    ingestion_records.append(
                        {
                            "doc_name": doc_name,
                            "company": doc_questions[0]["company"],
                            "doc_type": pdf_info.get("doc_type"),
                            "page_count": pdf_info.get("page_count"),
                            "pdf_sha256": pdf_info.get("sha256"),
                            "session_id": session_id,
                            "document_id": document_id,
                            "http_status": http_status,
                            "status": ingest_status,
                            "error": ingest_error,
                            "ingestion_ms": ingestion_ms,
                        }
                    )
                    print(f"    -> ingest={ingest_status} ({ingestion_ms:.1f} ms)")

                    for q in doc_questions:
                        if ingest_status != "ready" or not document_id:
                            predictions.append(
                                {
                                    **q,
                                    "session_id": session_id,
                                    "document_id": document_id,
                                    "execution_status": "ingestion_failed",
                                    "error": ingest_error or f"ingest={ingest_status}",
                                    "http_status": None,
                                    "latency_ms": None,
                                    "response": None,
                                }
                            )
                            continue
                        qt0 = time.perf_counter()
                        try:
                            ask_resp = client.post(
                                "/ask",
                                headers=headers,
                                json={
                                    "document_id": document_id,
                                    "question": q["question"],
                                },
                            )
                            latency_ms = round((time.perf_counter() - qt0) * 1000, 2)
                            if ask_resp.status_code != 200:
                                predictions.append(
                                    {
                                        **q,
                                        "session_id": session_id,
                                        "document_id": document_id,
                                        "execution_status": "http_error",
                                        "error": (
                                            f"POST /ask HTTP {ask_resp.status_code}: "
                                            f"{ask_resp.text[:300]}"
                                        ),
                                        "http_status": ask_resp.status_code,
                                        "latency_ms": latency_ms,
                                        "response": None,
                                    }
                                )
                            else:
                                body = ask_resp.json()
                                predictions.append(
                                    {
                                        **q,
                                        "session_id": session_id,
                                        "document_id": document_id,
                                        "execution_status": "ok",
                                        "error": None,
                                        "http_status": ask_resp.status_code,
                                        "latency_ms": latency_ms,
                                        "response": body,
                                    }
                                )
                                print(
                                    f"    Q {q['financebench_id']} [{q['question_type']}] "
                                    f"status={body.get('status')} ({latency_ms:.1f} ms)"
                                )
                        except Exception as exc:  # noqa: BLE001
                            latency_ms = round((time.perf_counter() - qt0) * 1000, 2)
                            predictions.append(
                                {
                                    **q,
                                    "session_id": session_id,
                                    "document_id": document_id,
                                    "execution_status": "exception",
                                    "error": f"{type(exc).__name__}: {exc}",
                                    "http_status": None,
                                    "latency_ms": latency_ms,
                                    "response": None,
                                }
                            )

            return {
                "ingestion": ingestion_records,
                "predictions": predictions,
                "peak_rss_mb": peak_rss_mb(),
                "provider_config": provider_config,
                "provider_usage": usage.snapshot(),
            }
        finally:
            for k, prev in old_env.items():
                if prev is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = prev


def main() -> None:
    base = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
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
        "--split",
        choices=("held_out", "development", "all"),
        default="held_out",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=base / "results" / "held-out-predictions.json",
    )
    parser.add_argument("--poll-timeout", type=float, default=180.0)
    parser.add_argument(
        "--mode",
        choices=("deterministic", "api-assisted", "hybrid"),
        default="deterministic",
    )
    parser.add_argument("--max-api-calls", type=int, default=40)

    parser.add_argument(
        "--allow-backend-changes",
        action="store_true",
        help=(
            "Run a post-baseline candidate evaluation. The artifact records the "
            "backend source-diff hash and is not labeled as the original baseline."
        ),
    )
    args = parser.parse_args()

    if args.output.exists():
        parser.error(f"Output already exists (create-only): {args.output}")

    try:
        evaluation_config(args.mode, args.max_api_calls)
    except ValueError as exc:
        parser.error(str(exc))
    if args.mode != "deterministic" and not args.allow_backend_changes:
        parser.error("Live provider experiments require --allow-backend-changes")
    integrity = verify_baseline_integrity(
        require_backend_match=not args.allow_backend_changes
    )
    manifest, pdf_manifest, raw, manifest_hash, pdf_hash, question_hash = (
        read_frozen_inputs(args.manifest, args.pdf_manifest, args.questions)
    )
    blind_questions = load_blind_question_bytes(raw, manifest, args.split)
    verify_question_set(blind_questions, manifest, args.split)

    started_at = datetime.now(UTC).isoformat()
    run_data = run_evaluation(
        blind_questions,
        pdf_manifest,
        poll_timeout_s=args.poll_timeout,
        mode=args.mode,
        max_api_calls=args.max_api_calls,
    )
    finished_at = datetime.now(UTC).isoformat()

    artifact = {
        "schema_version": 1,
        "dataset": "Patronus AI FinanceBench open-source sample",
        "split": args.split,
        "evaluation_mode": integrity["evaluation_mode"],
        "split_label": (
            "public, pre-registered, issuer-held-out (not blind)"
            if args.split == "held_out"
            else f"public, pre-registered ({args.split}, not blind)"
        ),
        "integrity": integrity,
        "config": {
            **run_data["provider_config"],
            "provider_usage": run_data["provider_usage"],
            "dense_retrieval": False,
            "reranking": False,
            "storage_backend": "local",
            "database": "disposable SQLite",
            "session_isolation": "one X-Session-Id per document",
            "routes": ["POST /documents", "GET /documents/{id}/status", "POST /ask"],
        },
        "manifest_sha256": manifest_hash,
        "pdf_manifest_sha256": pdf_hash,
        "question_file_sha256": question_hash,
        "started_at": started_at,
        "finished_at": finished_at,
        "peak_rss_mb": run_data["peak_rss_mb"],
        "counts": {
            "questions": len(run_data["predictions"]),
            "documents": len(run_data["ingestion"]),
            "documents_ready": sum(
                1 for r in run_data["ingestion"] if r["status"] == "ready"
            ),
            "documents_missing_pdf": sum(
                1 for r in run_data["ingestion"] if r["status"] == "missing_pdf"
            ),
            "documents_failed": sum(
                1
                for r in run_data["ingestion"]
                if r["status"] not in {"ready", "missing_pdf"}
            ),
            "execution_ok": sum(
                1 for p in run_data["predictions"] if p["execution_status"] == "ok"
            ),
            "execution_errors": sum(
                1 for p in run_data["predictions"] if p["execution_status"] != "ok"
            ),
        },
        "ingestion": run_data["ingestion"],
        "predictions": run_data["predictions"],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(artifact, target, indent=2, ensure_ascii=False)
        target.write("\n")
    print(json.dumps(artifact["counts"], indent=2))
    print(f"Peak RSS: {artifact['peak_rss_mb']} MiB")
    print(f"Sealed predictions: {args.output}")
    print(json.dumps(run_data["provider_usage"], indent=2))
    usage = run_data["provider_usage"]
    if args.mode != "deterministic" and (
        not usage["content_responses"]
        or usage["budget_rejections"]
        or usage["fatal_http_status"]
        or usage["oversize_rejections"]
    ):
        sys.exit(
            "BLOCKED: no usable provider content or exhausted API budget; do not report this as a completed live comparison."
        )
    if args.mode == "deterministic" and (
        usage["attempts"] or usage["budget_rejections"]
    ):
        sys.exit("BLOCKED: unexpected provider activity in deterministic arm")


if __name__ == "__main__":
    main()
