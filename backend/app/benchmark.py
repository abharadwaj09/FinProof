"""Read recorded results and launch only the fixed, offline Apple demo."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from statistics import median
from time import monotonic

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from .documents import DB, SessionID, demo
from .pipeline import UploadError
from .seed import REPORT
from .storage import pdf_source

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "evaluation/results"
router = APIRouter(prefix="/benchmark", tags=["Benchmark"])
lock = threading.Lock()
next_run = 0.0


class Demo(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Miss(BaseModel):
    id: str
    question: str
    answer: str
    expected_value: str | None
    expected_unit: str | None
    note: str
    reason: str


class SummaryRun(BaseModel):
    system: str
    parser: str
    model: str | None
    retrieval: str | None
    timestamp: str
    git_commit: str
    key_hash: str
    pdf_hash: str
    metrics: dict[str, str]
    categories: dict[str, str]
    misses: list[Miss]


def rate(rows, field="correct"):
    n = sum(bool(r[field]) for r in rows)
    return f"{n} of {len(rows)} ({100 * n / len(rows):.1f}%)" if rows else "n/a"


def summarize(path):
    data = json.loads(path.read_text())
    rows = data.pop("rows")
    numeric = [r for r in rows if r["expected_value"] is not None]
    answers = [r for r in rows if not r["refused"] and not r.get("error")]
    refusal_set = [
        r for r in rows if r["category"] in ("clarification", "unanswerable")
    ]
    eligible = [
        r for r in rows if r["category"] != "trap" or r["expected_value"] is not None
    ]
    predicted = [r for r in eligible if r["refused"]]
    hits = sum(r["expected_value"] is None for r in predicted)

    def fraction(n, d):
        return f"{n} of {d} ({100 * n / d:.1f}%)" if d else "n/a"

    # Count each returned printed-page citation, including repeated pages
    # for different operands. Missing reference pages cannot earn credit.
    cited = [
        page is not None and page == row.get("source_page")
        for row in answers
        for page in row.get("pages", [])
    ]
    metrics = {
        "Numerical accuracy": rate(numeric),
        "Calculation correctness": rate(
            [r for r in rows if r["category"] == "calculation"]
        ),
        "Refusal precision": fraction(hits, len(predicted)),
        "Refusal recall": fraction(hits, len(refusal_set)),
        "Coverage": fraction(len(answers), len(rows)),
        "Citation precision": fraction(sum(cited), len(cited)),
        "Citation accuracy": rate(answers, "citation_correct")
        if not data["system"].startswith("A")
        else "n/a",
        "Median latency": f"{median(r['latency_ms'] for r in rows):.2f} ms",
    }
    categories = {
        cat: rate([r for r in rows if r["category"] == cat])
        for cat in sorted({r["category"] for r in rows})
    }
    return SummaryRun(
        **data,
        metrics=metrics,
        categories=categories,
        misses=[Miss.model_validate(r) for r in rows if not r["correct"]],
    )


def latest():
    runs = {}
    for path in sorted(RESULTS.glob("*.json"), reverse=True):
        system = path.stem.partition("-")[2]
        if system not in runs and system in (
            "A",
            "B",
            "A-extractive",
            "B-extractive",
            "C",
            "D",
        ):
            runs[system] = summarize(path)
    return [runs[k] for k in sorted(runs)]


@router.get("/results")
def results(session_id: SessionID) -> list[SummaryRun]:
    return latest()


def local_worker(path=REPORT):
    env = {**os.environ, "LLM_API_KEY": "", "LLM_MODEL": "", "LLM_PROVIDER": ""}
    env["BENCHMARK_PDF"] = str(path)
    env["STORAGE_BACKEND"] = "local"
    env["SEED_ON_START"] = "false"
    env["DATABASE_URL"] = "sqlite://"
    for key in (
        "SUPABASE_URL",
        "SUPABASE_SERVICE_KEY",
        "SUPABASE_BUCKET",
        "REDIS_URL",
        "OIDC_ISSUER",
        "OIDC_AUDIENCE",
        "OIDC_JWKS_URL",
        "DURABLE_PROCESSING",
    ):
        env[key] = ""
    subprocess.run(
        [sys.executable, "-m", "evaluation.custom_tests.run"],
        cwd=ROOT,
        env=env,
        check=True,
        timeout=120,
        stderr=subprocess.DEVNULL,
    )


@router.post("/run")
def run(body: Demo, session_id: SessionID, db: DB) -> list[SummaryRun]:
    global next_run
    if not lock.acquire(blocking=False):
        raise UploadError(429, "busy", "A demo run is already in progress.")
    try:
        if monotonic() < next_run:
            raise UploadError(
                429, "rate_limit", "Wait one minute before running the demo again."
            )
        next_run = monotonic() + 60
        try:
            if REPORT.is_file():
                local_worker()
            else:
                doc = demo(session_id, db)
                if doc is None:
                    raise UploadError(
                        503, "demo_unavailable", "Seed the Apple demo first."
                    )
                with pdf_source(doc.document_id) as path:
                    local_worker(path)
        except (subprocess.SubprocessError, OSError) as exc:
            raise UploadError(
                503, "run_failed", "Demo run failed. Check the Apple seed and retry."
            ) from exc
        return latest()
    finally:
        lock.release()
