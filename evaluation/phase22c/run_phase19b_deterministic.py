"""Genuinely deterministic Phase 19B replay with fail-fast network guard."""

from __future__ import annotations

import json
import math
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
P19B_DIR = ROOT / "evaluation" / "phase19b"
OUT_PATH = Path(__file__).resolve().parent / "phase19b_deterministic.json"
CANDIDATES_DIR = P19B_DIR / "candidates"


def _git_head() -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()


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


def _approx_equal(actual: str | None, expected: str | None, tol: str | None) -> bool:
    if actual is None or expected is None:
        return False
    try:
        return abs(Decimal(actual) - Decimal(expected)) <= Decimal(tol or "0")
    except (InvalidOperation, ValueError):
        return False


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * p
    f, c = math.floor(k), math.ceil(k)
    return s[int(k)] if f == c else s[f] * (c - k) + s[c] * (k - f)


def main() -> int:
    # Enforce genuinely deterministic mode BEFORE importing/creating app.
    os.environ["LLM_PROVIDER"] = "none"
    os.environ.pop("LLM_API_KEY", None)
    os.environ["LLM_MODEL"] = ""
    os.environ["SEED_ON_START"] = "false"
    os.environ["ENABLE_DENSE_RETRIEVAL"] = "false"
    os.environ["ENABLE_RERANKER"] = "false"
    os.environ["STORAGE_BACKEND"] = "local"

    eff_provider, eff_model, eff_enabled = configuration()
    assert eff_provider == "none" and not eff_enabled, (
        f"Deterministic check failed: provider={eff_provider!r}, enabled={eff_enabled}"
    )

    def _forbid_outbound(*args, **kwargs):
        raise AssertionError(
            f"Outbound HTTP request attempted in deterministic mode: {args[:1]}"
        )

    httpx.post = _forbid_outbound  # type: ignore[assignment]
    httpx.get = _forbid_outbound  # type: ignore[assignment]

    questions = [
        json.loads(line)
        for line in (P19B_DIR / "questions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    frozen = json.loads((P19B_DIR / "frozen.json").read_text(encoding="utf-8"))
    pdf_docs = {
        key: pymupdf.open(CANDIDATES_DIR / info["filename"])
        for key, info in frozen["filings"].items()
    }

    commit = _git_head()
    with TemporaryDirectory() as tmp:
        tp = Path(tmp)
        db_url = f"sqlite:///{(tp / 'eval.db').as_posix()}"
        upload_dir = tp / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        os.environ["DATABASE_URL"] = db_url
        os.environ["UPLOAD_DIR"] = str(upload_dir)

        cfg = Config(str(ROOT / "backend" / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        with TestClient(create_app()) as client:
            headers = {"X-Session-Id": "phase22c-det-eval"}
            doc_ids: dict[str, str] = {}
            ingest_stats: dict[str, dict] = {}
            for key, info in frozen["filings"].items():
                pdf_bytes = (CANDIDATES_DIR / info["filename"]).read_bytes()
                t0 = time.perf_counter()
                r = client.post(
                    "/documents",
                    headers=headers,
                    files={"file": (info["filename"], pdf_bytes, "application/pdf")},
                )
                assert r.status_code in (200, 201, 202), r.text
                doc_id = r.json()["document_id"]
                doc_ids[key] = doc_id
                for _ in range(600):
                    st = client.get(
                        f"/documents/{doc_id}/status", headers=headers
                    ).json()
                    if st.get("stage") == "ready" or st.get("status") == "ready":
                        break
                    if st.get("stage") == "failed" or st.get("status") == "failed":
                        raise RuntimeError(f"Ingest failed for {key}: {st}")
                    time.sleep(0.25)
                ingest_stats[key] = {
                    "document_id": doc_id,
                    "ingest_s": round(time.perf_counter() - t0, 2),
                }
                print("Ingested", key, ingest_stats[key], flush=True)

            rows = []
            latencies = []
            for q in questions:
                body = (
                    {
                        "document_id": doc_ids[q["doc_keys"][0]],
                        "question": q["question"],
                    }
                    if len(q["doc_keys"]) == 1
                    else {
                        "document_ids": [doc_ids[k] for k in q["doc_keys"]],
                        "question": q["question"],
                    }
                )
                t0 = time.perf_counter()
                resp = client.post("/ask", headers=headers, json=body)
                lat_ms = round((time.perf_counter() - t0) * 1000, 1)
                latencies.append(lat_ms)
                data = (
                    resp.json() if resp.status_code == 200 else {"status": "http_error"}
                )

                exp_status = q["expected_status"]
                act_status = data.get("status")
                is_refusal = exp_status == "insufficient_evidence"
                act_val = (data.get("result") or {}).get("value")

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
                cell_hits = 0
                for c in cites:
                    dk = q["doc_keys"][0]
                    for k, did in doc_ids.items():
                        if c.get("document_id") == did:
                            dk = k
                    if q["expected_raw_texts"]:
                        if any(
                            _cell_replay_matches(pdf_docs[dk], c, raw)
                            for raw in q["expected_raw_texts"]
                        ):
                            cell_hits += 1
                    elif _cell_replay_matches(pdf_docs[dk], c, None):
                        cell_hits += 1

                ev_recall = (
                    bool(exp_pgs and exp_pgs.issubset(set(cited_pgs)))
                    if not is_refusal
                    else ref_ok
                )
                rows.append(
                    {
                        "id": q["id"],
                        "category": q["category"],
                        "expected_status": exp_status,
                        "actual_status": act_status,
                        "expected_value": q["expected_value"],
                        "actual_value": act_val,
                        "num_correct": num_ok,
                        "refusal_correct": ref_ok,
                        "incorrectly_verified": bad_ver,
                        "cite_count": len(cites),
                        "cite_page_hits": cite_hits,
                        "cell_replay_hits": cell_hits,
                        "evidence_recall": ev_recall,
                        "cited_pages_1idx": cited_pgs,
                        "expected_pages_1idx": q["expected_pages_1idx"],
                        "latency_ms": lat_ms,
                    }
                )
                print(
                    f"{q['id']} [{q['category']}] status={act_status} num={num_ok} ref={ref_ok} cites={cite_hits}/{len(cites)} lat={lat_ms}ms",
                    flush=True,
                )

    num_qs = [r for r in rows if r["expected_status"] != "insufficient_evidence"]
    ref_qs = [r for r in rows if r["expected_status"] == "insufficient_evidence"]
    tot_c = sum(r["cite_count"] for r in rows)
    out = {
        "candidate_commit": commit,
        "mode": "deterministic",
        "effective_config": {
            "LLM_PROVIDER": eff_provider,
            "LLM_MODEL": eff_model,
            "LLM_ENABLED": eff_enabled,
            "outbound_http_guard": "enabled",
        },
        "classification": "developer-visible frozen evaluation (deterministic replay)",
        "questions_sha256": frozen["questions_sha256"],
        "ingest": ingest_stats,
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
            "evidence_recall": {
                "hits": sum(r["evidence_recall"] for r in num_qs),
                "total": len(num_qs),
            },
            "latency_ms": {
                "p50": round(_pct(latencies, 0.50), 1),
                "p95": round(_pct(latencies, 0.95), 1),
                "mean": round(statistics.mean(latencies), 1),
                "max": round(max(latencies), 1),
            },
        },
        "llm_requests": 0,
        "rows": rows,
    }
    OUT_PATH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("SUMMARY:", json.dumps(out["metrics"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
