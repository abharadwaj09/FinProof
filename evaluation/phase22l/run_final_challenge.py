"""Run the frozen Phase 22L final challenge (Pfizer + ExxonMobil) with full provenance."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
CANDIDATES = HERE / "candidates"
sys.path.insert(0, str(HERE))
from provenance import collect_provenance


def _install_http_guard() -> None:
    def _blocked(*args, **kwargs):
        raise AssertionError(f"Outbound HTTP blocked in deterministic eval: {args[:1]}")

    httpx.post = _blocked  # type: ignore[assignment]
    httpx.get = _blocked  # type: ignore[assignment]


def _approx_equal(actual: object, expected: object, tol_str: str) -> bool:
    if actual is None or expected is None:
        return False
    try:
        return abs(Decimal(str(actual)) - Decimal(str(expected))) <= Decimal(tol_str)
    except (InvalidOperation, ValueError):
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-root", required=True)
    ap.add_argument("--label", required=True)
    args = ap.parse_args()

    target = Path(args.repo_root).resolve()
    sys.path.insert(0, str(target / "backend"))
    sys.path.insert(0, str(target))

    os.environ.update(
        {
            "LLM_PROVIDER": "none",
            "LLM_API_KEY": "",
            "PYTHON_DOTENV_DISABLED": "1",
            "SEED_ON_START": "false",
            "STORAGE_BACKEND": "local",
            "ENABLE_DENSE_RETRIEVAL": "false",
            "ENABLE_RERANKER": "false",
        }
    )
    _install_http_guard()

    frozen_path = HERE / "frozen_challenge.json"
    qs_path = HERE / "questions.jsonl"
    frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
    doc_paths = {
        k: CANDIDATES / info["filename"] for k, info in frozen["filings"].items()
    }
    for k, info in frozen["filings"].items():
        assert hashlib.sha256(doc_paths[k].read_bytes()).hexdigest() == info["sha256"]

    prov = collect_provenance(target, Path(__file__), [frozen_path, qs_path], doc_paths)
    questions = [
        json.loads(ln)
        for ln in qs_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]

    td = Path(tempfile.mkdtemp(prefix=f"finproof_p22l_{args.label}_"))
    os.environ["DATABASE_URL"] = f"sqlite:///{td}/eval.db"
    os.environ["UPLOAD_DIR"] = str(td / "uploads")

    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient

    cfg = Config(str(target / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(target / "backend" / "migrations"))
    command.upgrade(cfg, "head")

    from app.main import create_app

    rows = []
    ingest = {}
    with TestClient(create_app()) as client:
        headers = {"X-Session-Id": f"p22l-{args.label}"}
        doc_ids = {}
        for key, info in frozen["filings"].items():
            t0 = time.perf_counter()
            r = client.post(
                "/documents",
                headers=headers,
                files={
                    "file": (
                        info["filename"],
                        doc_paths[key].read_bytes(),
                        "application/pdf",
                    )
                },
            )
            did = r.json()["document_id"]
            doc_ids[key] = did
            for _ in range(400):
                st = client.get(f"/documents/{did}/status", headers=headers).json()
                if st.get("stage") == "ready" or st.get("status") == "ready":
                    break
                time.sleep(0.25)
            ingest[key] = {
                "document_id": did,
                "ingest_s": round(time.perf_counter() - t0, 2),
            }
            print(f"[{args.label}] Ingested {key}: {ingest[key]}", flush=True)

        for q in questions:
            body = (
                {"document_id": doc_ids[q["doc_keys"][0]], "question": q["question"]}
                if len(q["doc_keys"]) == 1
                else {
                    "document_ids": [doc_ids[k] for k in q["doc_keys"]],
                    "question": q["question"],
                }
            )
            t0 = time.perf_counter()
            resp = client.post("/ask", headers=headers, json=body)
            lat_ms = round((time.perf_counter() - t0) * 1000, 1)
            data = resp.json() if resp.status_code == 200 else {"status": "http_error"}
            act_status = data.get("status")
            act_val = (data.get("result") or {}).get("value")
            is_refusal = q["expected_status"] == "insufficient_evidence"
            num_ok = (
                not is_refusal
                and act_status in ("verified", "verified_with_caveats")
                and _approx_equal(act_val, q["expected_value"], q["tolerance"])
            )
            ref_ok = is_refusal and act_status in (
                "insufficient_evidence",
                "needs_clarification",
                "refused",
            )
            bad_ver = act_status in ("verified", "verified_with_caveats") and not (
                num_ok if not is_refusal else False
            )
            cites = data.get("citations") or []
            cite_pages = [
                int(c["pdf_page_index"]) + 1
                for c in cites
                if c.get("pdf_page_index") is not None
            ]
            page_hits = sum(1 for pg in cite_pages if pg in q["expected_pages_1idx"])
            rows.append(
                {
                    "id": q["id"],
                    "category": q["category"],
                    "expected_status": q["expected_status"],
                    "actual_status": act_status,
                    "expected_value": q["expected_value"],
                    "actual_value": str(act_val) if act_val is not None else None,
                    "num_correct": num_ok,
                    "refusal_correct": ref_ok,
                    "incorrectly_verified": bad_ver,
                    "cite_count": len(cites),
                    "cite_page_hits": page_hits,
                    "cited_pages_1idx": cite_pages,
                    "answer": data.get("answer"),
                    "latency_ms": lat_ms,
                }
            )
            print(
                f"[{args.label}] {q['id']} [{q['category']}] status={act_status} "
                f"num={num_ok} ref={ref_ok} bad={bad_ver} cites={page_hits}/{len(cites)} lat={lat_ms}ms",
                flush=True,
            )

    num_qs = [r for r in rows if r["expected_status"] == "verified"]
    ref_qs = [r for r in rows if r["expected_status"] == "insufficient_evidence"]
    unfam_qs = [r for r in rows if r["category"] == "unfamiliar_raw_label"]
    mh_qs = [r for r in rows if r["category"] == "adaptive_multihop"]
    lats = sorted(r["latency_ms"] for r in rows)
    out = {
        "label": args.label,
        "provenance": prov,
        "ingest": ingest,
        "metrics": {
            "numerical_accuracy": {
                "hits": sum(r["num_correct"] for r in num_qs),
                "total": len(num_qs),
            },
            "unfamiliar_raw_label_accuracy": {
                "hits": sum(r["num_correct"] for r in unfam_qs),
                "total": len(unfam_qs),
            },
            "adaptive_multihop_accuracy": {
                "hits": sum(r["num_correct"] for r in mh_qs),
                "total": len(mh_qs),
            },
            "refusal_accuracy": {
                "hits": sum(r["refusal_correct"] for r in ref_qs),
                "total": len(ref_qs),
            },
            "overall_success": {
                "hits": sum((r["num_correct"] or r["refusal_correct"]) for r in rows),
                "total": len(rows),
            },
            "incorrectly_verified": {
                "hits": sum(r["incorrectly_verified"] for r in rows),
                "total": len(rows),
            },
            "citation_precision": {
                "hits": sum(r["cite_page_hits"] for r in rows),
                "total": sum(r["cite_count"] for r in rows),
            },
            "latency_ms": {
                "mean": round(sum(lats) / len(lats), 1),
                "p50": lats[len(lats) // 2],
                "p95": lats[int(len(lats) * 0.95)],
            },
        },
        "rows": rows,
    }
    out_path = HERE / f"results_final_{args.label}.json"
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("SAVED:", out_path)
    print("PROVENANCE:", json.dumps(prov, indent=2))
    print("METRICS:", json.dumps(out["metrics"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
