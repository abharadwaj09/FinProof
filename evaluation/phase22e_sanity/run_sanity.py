"""Run untouched Phase 22E sanity check on NIKE FY2024 10-K in strictly deterministic mode."""

from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import subprocess
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pymupdf
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import create_app
from app.question_parser.llm import configuration

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PDF_PATH = ROOT / "evaluation" / "phase22c" / "candidates" / "nike_10k.pdf"
QS_PATH = HERE / "questions.jsonl"
FROZEN_PATH = HERE / "frozen.json"
OUT_PATH = HERE / "results_deterministic.json"


def _git_head() -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()


def _approx_equal(actual: str | None, expected: str | None, tol: str | None) -> bool:
    if actual is None or expected is None:
        return False
    try:
        return abs(Decimal(actual) - Decimal(expected)) <= Decimal(tol or "0")
    except (InvalidOperation, ValueError):
        return False


def _norm_num_text(s: str) -> str:
    return (
        re.sub(r"[\s,\u2005\u00a0$()]", "", s or "").replace("−", "-").replace("–", "-")
    )


def _cell_replay_matches(
    pdf_doc: pymupdf.Document, cite: dict, expected_raw: str | None
) -> bool:
    idx = cite.get("pdf_page_index")
    bbox = cite.get("bbox")
    if idx is None or not bbox or len(bbox) != 4 or idx < 0 or idx >= len(pdf_doc):
        return False
    page = pdf_doc[idx]
    rect = pymupdf.Rect(bbox[0], bbox[1], bbox[2], bbox[3])
    clip = pymupdf.Rect(rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2)
    extracted = page.get_text("text", clip=clip).strip()
    if not extracted:
        return False
    if expected_raw:
        return _norm_num_text(expected_raw) in _norm_num_text(
            extracted
        ) or _norm_num_text(extracted) in _norm_num_text(expected_raw)
    return True


def main() -> int:
    os.environ["LLM_PROVIDER"] = "none"
    os.environ.pop("LLM_API_KEY", None)
    os.environ["LLM_MODEL"] = ""
    os.environ["SEED_ON_START"] = "false"
    os.environ["ENABLE_DENSE_RETRIEVAL"] = "false"
    os.environ["ENABLE_RERANKER"] = "false"
    os.environ["STORAGE_BACKEND"] = "local"

    eff_p, _eff_m, eff_e = configuration()
    assert eff_p == "none" and not eff_e

    def _forbid(*args, **kwargs):
        raise AssertionError(f"Outbound HTTP call attempted: {args[:1]}")

    httpx.post = _forbid  # type: ignore[assignment]
    httpx.get = _forbid  # type: ignore[assignment]

    q_sha = hashlib.sha256(QS_PATH.read_bytes()).hexdigest()
    pdf_bytes = PDF_PATH.read_bytes()
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    frozen = {
        "classification": "untouched frozen developer-authored sanity check",
        "questions_sha256": q_sha,
        "filing": {
            "company": "NIKE, Inc.",
            "filename": "nike_10k.pdf",
            "url": "https://s1.q4cdn.com/806093406/files/doc_financials/2024/ar/427857-1-_7_Nike-2024-Combo_Form-10-K_WR.pdf",
            "sha256": pdf_sha,
            "basis": "US GAAP",
        },
    }
    FROZEN_PATH.write_text(json.dumps(frozen, indent=2) + "\n", encoding="utf-8")

    questions = [
        json.loads(line)
        for line in QS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    pdf_doc = pymupdf.open(PDF_PATH)

    with TemporaryDirectory() as tmp:
        tp = Path(tmp)
        db_url = f"sqlite:///{(tp / 's.db').as_posix()}"
        upload_dir = tp / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        os.environ["DATABASE_URL"] = db_url
        os.environ["UPLOAD_DIR"] = str(upload_dir)

        cfg = Config(str(ROOT / "backend" / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        with TestClient(create_app()) as client:
            headers = {"X-Session-Id": "phase22e-sanity"}
            r = client.post(
                "/documents",
                headers=headers,
                files={"file": ("nike_10k.pdf", pdf_bytes, "application/pdf")},
            )
            assert r.status_code in (200, 201, 202), r.text
            doc_id = r.json()["document_id"]
            for _ in range(600):
                st = client.get(f"/documents/{doc_id}/status", headers=headers).json()
                if st.get("stage") == "ready" or st.get("status") == "ready":
                    break
                time.sleep(0.25)

            rows = []
            latencies = []
            for q in questions:
                t0 = time.perf_counter()
                resp = client.post(
                    "/ask",
                    headers=headers,
                    json={"document_id": doc_id, "question": q["question"]},
                )
                lat_ms = round((time.perf_counter() - t0) * 1000, 1)
                latencies.append(lat_ms)
                data = (
                    resp.json() if resp.status_code == 200 else {"status": "http_error"}
                )

                act_status = data.get("status")
                act_val = (data.get("result") or {}).get("value")
                is_refusal = q["expected_status"] == "insufficient_evidence"
                num_ok = False
                ref_ok = False
                bad_ver = False
                if is_refusal:
                    ref_ok = act_status in (
                        "insufficient_evidence",
                        "needs_clarification",
                        "refused",
                    )
                    bad_ver = act_status in ("verified", "verified_with_caveats")
                else:
                    num_ok = act_status in (
                        "verified",
                        "verified_with_caveats",
                    ) and _approx_equal(act_val, q["expected_value"], q["tolerance"])
                    bad_ver = (
                        act_status in ("verified", "verified_with_caveats")
                        and not num_ok
                    )
                cites = data.get("citations") or []
                cited_pgs = [
                    c["pdf_page_index"] + 1
                    for c in cites
                    if c.get("pdf_page_index") is not None
                ]
                exp_pgs = set(q["expected_pages_1idx"])
                cite_hits = sum(1 for p in cited_pgs if p in exp_pgs)
                cell_hits = sum(
                    1
                    for c in cites
                    if any(
                        _cell_replay_matches(pdf_doc, c, raw)
                        for raw in q["expected_raw_texts"]
                    )
                )
                rows.append(
                    {
                        "id": q["id"],
                        "category": q["category"],
                        "actual_status": act_status,
                        "num_correct": num_ok,
                        "refusal_correct": ref_ok,
                        "incorrectly_verified": bad_ver,
                        "cite_count": len(cites),
                        "cite_page_hits": cite_hits,
                        "cell_replay_hits": cell_hits,
                        "answer": data.get("answer"),
                        "latency_ms": lat_ms,
                    }
                )
                print(
                    f"[SANITY] {q['id']} status={act_status} num={num_ok} ref={ref_ok} cites={cite_hits}/{len(cites)} lat={lat_ms}ms",
                    flush=True,
                )

    num_qs = [
        r
        for r in rows
        if r["category"] not in ("ambiguous", "out_of_scope", "adversarial")
    ]
    ref_qs = [
        r for r in rows if r["category"] in ("ambiguous", "out_of_scope", "adversarial")
    ]
    tot_c = sum(r["cite_count"] for r in rows)
    out = {
        "candidate_commit": _git_head(),
        "mode": "deterministic",
        "questions_sha256": q_sha,
        "filing_sha256": pdf_sha,
        "metrics": {
            "numerical_accuracy": {
                "hits": sum(r["num_correct"] for r in num_qs),
                "total": len(num_qs),
            },
            "refusal_accuracy": {
                "hits": sum(r["refusal_correct"] for r in ref_qs),
                "total": len(ref_qs),
            },
            "overall_success": {
                "hits": sum(r["num_correct"] or r["refusal_correct"] for r in rows),
                "total": len(rows),
            },
            "incorrectly_verified": {
                "hits": sum(r["incorrectly_verified"] for r in rows),
                "total": len(rows),
            },
            "citation_precision": {
                "hits": sum(r["cite_page_hits"] for r in rows),
                "total": tot_c,
            },
            "cell_bbox_accuracy": {
                "hits": sum(r["cell_replay_hits"] for r in rows),
                "total": tot_c,
            },
            "latency_ms": {
                "p50": round(statistics.median(latencies), 1),
                "mean": round(statistics.mean(latencies), 1),
            },
        },
        "rows": rows,
    }
    OUT_PATH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("SANITY METRICS:", json.dumps(out["metrics"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
