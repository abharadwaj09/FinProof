"""Phase 19B fresh frozen custom evaluation + unverified Gemini RAG baseline."""

from __future__ import annotations

import json
import math
import os
import re
import statistics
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

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = Path(__file__).resolve().parent
QS_PATH = EVAL_DIR / "questions.jsonl"
FROZEN_PATH = EVAL_DIR / "frozen.json"
CANDIDATES_DIR = Path(
    os.environ.get(
        "FINPROOF_CANDIDATES_DIR",
        str(EVAL_DIR / "candidates"),
    )
)

RAG_SUBSET_IDS = [
    "p19b-01",
    "p19b-03",
    "p19b-07",
    "p19b-09",
    "p19b-13",
    "p19b-15",
    "p19b-17",
    "p19b-19",
    "p19b-21",
    "p19b-28",
    "p19b-30",
    "p19b-34",
]


def _load_dotenv_if_needed() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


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
    # Expand slightly by 2pt for PyMuPDF clip rounding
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
        a = Decimal(actual)
        e = Decimal(expected)
        t = Decimal(tol or "0")
        return abs(a - e) <= t
    except (InvalidOperation, ValueError):
        return False


def _percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] * (c - k) + s[c] * (k - f)


def _bm25_pages(
    pdf_docs: dict[str, pymupdf.Document],
    doc_keys: list[str],
    question: str,
    top_k: int = 5,
) -> list[tuple[str, int, str]]:
    tokens = set(re.findall(r"[a-z0-9]{3,}", question.lower()))
    scored = []
    for dk in doc_keys:
        doc = pdf_docs[dk]
        for i, page in enumerate(doc):
            txt = page.get_text("text")
            low = txt.lower()
            score = sum(low.count(t) for t in tokens)
            if score > 0:
                scored.append((score, dk, i + 1, txt[:3500]))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [(dk, pg, txt) for _, dk, pg, txt in scored[:top_k]]


def _run_rag_baseline(
    questions: list[dict],
    pdf_docs: dict[str, pymupdf.Document],
    api_key: str,
    model: str,
) -> dict:
    subset = [q for q in questions if q["id"] in RAG_SUBSET_IDS]
    rows = []
    for q in subset:
        chunks = _bm25_pages(pdf_docs, q["doc_keys"], q["question"], top_k=5)
        ctx = "\n\n".join(f"[{dk} PDF page {pg}]\n{txt}" for dk, pg, txt in chunks)
        prompt = (
            "You are a financial QA assistant. Answer ONLY from the provided excerpts. "
            'Return JSON with keys: {"status": "answered"|"refused", "numeric_value": number|null, '
            '"unit": string|null, "cited_pages": [int], "answer": string}. '
            "Express monetary values in base USD (e.g. $47,061 million = 47061000000) or percentages as numbers (e.g. 61.06).\n\n"
            f"Question: {q['question']}\n\nExcerpts:\n{ctx}"
        )
        t0 = time.perf_counter()
        parsed = None
        error = None
        tokens = {}
        try:
            resp = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": 0,
                        "maxOutputTokens": 512,
                    },
                },
                timeout=20.0,
            )
            if resp.status_code == 429:
                error = "http_429_rate_limited"
            elif resp.status_code >= 400:
                error = f"http_{resp.status_code}"
            else:
                data = resp.json()
                tokens = data.get("usageMetadata", {})
                txt = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(txt)
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            error = str(exc)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)

        is_refusal_expected = q["expected_status"] == "insufficient_evidence"
        correct = False
        unsupported_claim = False
        cite_correct = False
        if parsed and not error:
            if is_refusal_expected:
                correct = (
                    parsed.get("status") == "refused"
                    or parsed.get("numeric_value") is None
                )
                unsupported_claim = (
                    parsed.get("status") == "answered"
                    and parsed.get("numeric_value") is not None
                )
            else:
                val = parsed.get("numeric_value")
                tol = q["tolerance"] or "0.05"
                if q["expected_unit"] in {"%", "pp", "ratio"}:
                    tol = "0.05"
                else:
                    tol = str(max(Decimal(tol), Decimal(1000000)))
                correct = val is not None and _approx_equal(
                    str(val), q["expected_value"], tol
                )
                cited = set(parsed.get("cited_pages") or [])
                exp = set(q["expected_pages_1idx"])
                cite_correct = bool(cited and cited.issubset(exp))
                if not correct and parsed.get("status") == "answered":
                    unsupported_claim = True

        rows.append(
            {
                "id": q["id"],
                "category": q["category"],
                "expected_status": q["expected_status"],
                "error": error,
                "parsed": parsed,
                "correct": correct,
                "unsupported_claim": unsupported_claim,
                "cite_correct": cite_correct,
                "latency_ms": latency_ms,
                "tokens": tokens,
            }
        )
        time.sleep(0.5)
    return {"model": model, "rows": rows}


def main() -> int:
    _load_dotenv_if_needed()
    questions = [
        json.loads(line)
        for line in QS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    frozen = json.loads(FROZEN_PATH.read_text(encoding="utf-8"))

    pdf_docs = {
        key: pymupdf.open(CANDIDATES_DIR / info["filename"])
        for key, info in frozen["filings"].items()
    }

    api_key = os.environ.get("LLM_API_KEY", "")
    model = os.environ.get("LLM_MODEL", "gemini-2.5-flash")

    with TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db_url = f"sqlite:///{(tmp_path / 'eval.db').as_posix()}"
        upload_dir = tmp_path / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        os.environ["DATABASE_URL"] = db_url
        os.environ["UPLOAD_DIR"] = str(upload_dir)
        os.environ["STORAGE_BACKEND"] = "local"
        os.environ["SEED_ON_START"] = "false"
        os.environ["ENABLE_DENSE_RETRIEVAL"] = "false"
        os.environ["ENABLE_RERANKER"] = "false"
        if api_key:
            os.environ["LLM_PROVIDER"] = "gemini"
            os.environ["LLM_MODEL"] = model
            os.environ.setdefault("LLM_MIN_INTERVAL_SECONDS", "4.2")

        cfg = Config(str(ROOT / "backend" / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        app = create_app()
        with TestClient(app) as client:
            headers = {"X-Session-Id": "phase19b-eval"}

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
                assert r.status_code in (200, 201, 202), (
                    f"Upload failed for {key}: {r.status_code} {r.text}"
                )
                doc_id = r.json()["document_id"]
                doc_ids[key] = doc_id
                # Wait for ready
                for _ in range(600):
                    st = client.get(
                        f"/documents/{doc_id}/status", headers=headers
                    ).json()
                    if st.get("stage") == "ready" or st.get("status") == "ready":
                        break
                    if st.get("stage") == "failed" or st.get("status") == "failed":
                        raise RuntimeError(f"Ingestion failed for {key}: {st}")
                    time.sleep(0.5)
                else:
                    raise RuntimeError(f"Timeout waiting for {key}: {st}")
                ingest_stats[key] = {
                    "document_id": doc_id,
                    "status": st.get("status"),
                    "disclosure_status": st.get("disclosure_status"),
                    "ingest_s": round(time.perf_counter() - t0, 2),
                }
                print("Ingested", key, ingest_stats[key], flush=True)

            eval_rows = []
            latencies = []
            llm_stats = {
                "calls": 0,
                "accepted": 0,
                "rejected_or_fallback": 0,
                "prompt_tokens": 0,
                "output_tokens": 0,
            }

            for q in questions:
                t0 = time.perf_counter()
                if len(q["doc_keys"]) == 1:
                    body = {
                        "document_id": doc_ids[q["doc_keys"][0]],
                        "question": q["question"],
                    }
                else:
                    body = {
                        "document_ids": [doc_ids[k] for k in q["doc_keys"]],
                        "question": q["question"],
                    }
                resp = client.post("/ask", headers=headers, json=body)
                latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                latencies.append(latency_ms)
                data = (
                    resp.json()
                    if resp.status_code == 200
                    else {"status": "http_error", "detail": resp.text}
                )

                trace = data.get("trace") or {}
                if trace.get("llm_invoked") or data.get("parser_source") == "llm":
                    llm_stats["calls"] += 1
                    if trace.get("llm_accepted") or data.get("status") in (
                        "verified",
                        "verified_with_caveats",
                    ):
                        llm_stats["accepted"] += 1
                    else:
                        llm_stats["rejected_or_fallback"] += 1
                llm_stats["prompt_tokens"] += int(trace.get("prompt_tokens") or 0)
                llm_stats["output_tokens"] += int(trace.get("output_tokens") or 0)

                exp_status = q["expected_status"]
                act_status = data.get("status")
                is_refusal_expected = exp_status == "insufficient_evidence"
                act_val = (data.get("result") or {}).get("value")

                num_correct = False
                refusal_correct = False
                incorrectly_verified = False

                if is_refusal_expected:
                    refusal_correct = act_status in (
                        "insufficient_evidence",
                        "needs_clarification",
                        "refused",
                    )
                    if act_status in ("verified", "verified_with_caveats"):
                        incorrectly_verified = True
                else:
                    num_correct = act_status in (
                        "verified",
                        "verified_with_caveats",
                    ) and _approx_equal(act_val, q["expected_value"], q["tolerance"])
                    if (
                        act_status in ("verified", "verified_with_caveats")
                        and not num_correct
                    ):
                        incorrectly_verified = True

                cites = data.get("citations") or []
                cited_pages_1idx = [
                    c["pdf_page_index"] + 1
                    for c in cites
                    if c.get("pdf_page_index") is not None
                ]
                exp_pages = set(q["expected_pages_1idx"])
                cite_page_hits = sum(1 for p in cited_pages_1idx if p in exp_pages)

                # Cell / bbox replay check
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

                # Evidence recall: all expected pages covered
                evidence_recall = (
                    bool(exp_pages and exp_pages.issubset(set(cited_pages_1idx)))
                    if not is_refusal_expected
                    else refusal_correct
                )

                eval_rows.append(
                    {
                        "id": q["id"],
                        "category": q["category"],
                        "question": q["question"],
                        "expected_status": exp_status,
                        "actual_status": act_status,
                        "expected_value": q["expected_value"],
                        "actual_value": act_val,
                        "num_correct": num_correct,
                        "refusal_correct": refusal_correct,
                        "incorrectly_verified": incorrectly_verified,
                        "cite_count": len(cites),
                        "cite_page_hits": cite_page_hits,
                        "cell_replay_hits": cell_hits,
                        "evidence_recall": evidence_recall,
                        "cited_pages_1idx": cited_pages_1idx,
                        "expected_pages_1idx": q["expected_pages_1idx"],
                        "narrative_status": data.get("narrative_status"),
                        "latency_ms": latency_ms,
                        "answer": data.get("answer"),
                    }
                )
                print(
                    f"{q['id']} [{q['category']}] status={act_status} num={num_correct} ref={refusal_correct} cites={cite_page_hits}/{len(cites)} lat={latency_ms}ms",
                    flush=True,
                )

    rag_results = None
    if api_key and os.environ.get("FINPROOF_SKIP_RAG") != "1":
        rag_results = _run_rag_baseline(questions, pdf_docs, api_key, model)

    num_qs = [r for r in eval_rows if r["expected_status"] != "insufficient_evidence"]
    ref_qs = [r for r in eval_rows if r["expected_status"] == "insufficient_evidence"]
    total_cites = sum(r["cite_count"] for r in eval_rows)
    total_cite_hits = sum(r["cite_page_hits"] for r in eval_rows)
    total_cell_hits = sum(r["cell_replay_hits"] for r in eval_rows)

    summary = {
        "candidate_commit": frozen["candidate_commit"],
        "classification": frozen["classification"],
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
                "hits": sum(
                    r["num_correct"] or r["refusal_correct"] for r in eval_rows
                ),
                "total": len(eval_rows),
            },
            "incorrectly_verified": {
                "hits": sum(r["incorrectly_verified"] for r in eval_rows),
                "total": len(eval_rows),
            },
            "citation_precision": {"hits": total_cite_hits, "total": total_cites},
            "cell_bbox_accuracy": {"hits": total_cell_hits, "total": total_cites},
            "evidence_recall": {
                "hits": sum(r["evidence_recall"] for r in num_qs),
                "total": len(num_qs),
            },
            "latency_ms": {
                "p50": round(_percentile(latencies, 0.50), 1),
                "p95": round(_percentile(latencies, 0.95), 1),
                "mean": round(statistics.mean(latencies), 1) if latencies else 0.0,
                "max": round(max(latencies), 1) if latencies else 0.0,
            },
        },
        "llm_stats": llm_stats,
        "rows": eval_rows,
    }
    out_name = os.environ.get("FINPROOF_EVAL_OUT", "results.json")
    (EVAL_DIR / out_name).write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    if rag_results is not None:
        (EVAL_DIR / "baseline_comparison.json").write_text(
            json.dumps(rag_results, indent=2) + "\n", encoding="utf-8"
        )
    print("SUMMARY:", json.dumps(summary["metrics"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
