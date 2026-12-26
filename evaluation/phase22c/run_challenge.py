"""Evaluate frozen Phase 22C challenge set across Configs A (deterministic), B (hybrid), and C (RAG baseline)."""

from __future__ import annotations

import argparse
import hashlib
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
from evaluation.phase22c.quota import QuotaManager

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CANDIDATES_DIR = HERE / "candidates"
FROZEN_PATH = HERE / "frozen.json"
QS_PATH = HERE / "questions.jsonl"

RAG_SUBSET_IDS = [
    "p22c-01",
    "p22c-03",
    "p22c-05",
    "p22c-07",
    "p22c-10",
    "p22c-13",
    "p22c-16",
    "p22c-19",
    "p22c-21",
    "p22c-23",
    "p22c-25",
    "p22c-28",
]


def _load_dotenv_if_needed() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _git_head() -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()


def _norm_num_text(s: str) -> str:
    return (
        re.sub(r"[\s,\u2005\u00a0$€£()]", "", s or "")
        .replace("−", "-")
        .replace("–", "-")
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


def _bm25_pages(
    pdf_docs: dict[str, pymupdf.Document],
    doc_keys: list[str],
    question: str,
    top_k: int = 5,
) -> list[tuple[str, int, str]]:
    tokens = set(re.findall(r"[a-z0-9]{3,}", question.lower()))
    scored = []
    for dk in doc_keys:
        for i, page in enumerate(pdf_docs[dk]):
            txt = page.get_text("text")
            low = txt.lower()
            score = sum(low.count(t) for t in tokens)
            if score > 0:
                scored.append((score, dk, i + 1, txt[:3500]))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [(dk, pg, txt) for _, dk, pg, txt in scored[:top_k]]


def _verify_frozen_digests(frozen: dict) -> None:
    q_sha = hashlib.sha256(QS_PATH.read_bytes()).hexdigest()
    assert q_sha == frozen["questions_sha256"], "Questions checksum mismatch!"
    for key, info in frozen["filings"].items():
        p_sha = hashlib.sha256(
            (CANDIDATES_DIR / info["filename"]).read_bytes()
        ).hexdigest()
        assert p_sha == info["sha256"], f"PDF checksum mismatch for {key}!"


def _run_finproof(
    mode: str,
    questions: list[dict],
    frozen: dict,
    pdf_docs: dict[str, pymupdf.Document],
) -> dict:
    if mode == "A":
        os.environ["LLM_PROVIDER"] = "none"
        os.environ.pop("LLM_API_KEY", None)
        os.environ["LLM_MODEL"] = ""

        def _forbid(*args, **kwargs):
            raise AssertionError(
                f"Outbound HTTP call attempted in deterministic Config A: {args[:1]}"
            )

        httpx.post = _forbid  # type: ignore[assignment]
        httpx.get = _forbid  # type: ignore[assignment]
    else:
        _load_dotenv_if_needed()
        os.environ["LLM_PROVIDER"] = "gemini"
        os.environ["LLM_MODEL"] = "gemini-3.5-flash-lite"
        os.environ["LLM_MIN_INTERVAL_SECONDS"] = "5.5"

    os.environ["SEED_ON_START"] = "false"
    os.environ["ENABLE_DENSE_RETRIEVAL"] = "false"
    os.environ["ENABLE_RERANKER"] = "false"
    os.environ["STORAGE_BACKEND"] = "local"

    eff_p, eff_m, eff_e = configuration()
    if mode == "A":
        assert eff_p == "none" and not eff_e

    commit = _git_head()
    with TemporaryDirectory() as tmp:
        tp = Path(tmp)
        db_url = f"sqlite:///{(tp / 'chal.db').as_posix()}"
        upload_dir = tp / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        os.environ["DATABASE_URL"] = db_url
        os.environ["UPLOAD_DIR"] = str(upload_dir)

        cfg = Config(str(ROOT / "backend" / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")

        with TestClient(create_app()) as client:
            headers = {"X-Session-Id": f"phase22c-config-{mode}"}
            doc_ids: dict[str, str] = {}
            ingest: dict[str, dict] = {}
            for key, info in frozen["filings"].items():
                t0 = time.perf_counter()
                r = client.post(
                    "/documents",
                    headers=headers,
                    files={
                        "file": (
                            info["filename"],
                            (CANDIDATES_DIR / info["filename"]).read_bytes(),
                            "application/pdf",
                        )
                    },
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
                ingest[key] = {
                    "document_id": doc_id,
                    "ingest_s": round(time.perf_counter() - t0, 2),
                }
                print(f"[{mode}] Ingested {key}: {ingest[key]}", flush=True)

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
                        "answer": data.get("answer"),
                        "latency_ms": lat_ms,
                    }
                )
                print(
                    f"[{mode}] {q['id']} [{q['category']}] status={act_status} num={num_ok} ref={ref_ok} cites={cite_hits}/{len(cites)} lat={lat_ms}ms",
                    flush=True,
                )

    num_qs = [r for r in rows if r["expected_status"] != "insufficient_evidence"]
    ref_qs = [r for r in rows if r["expected_status"] == "insufficient_evidence"]
    answered_num = [
        r for r in num_qs if r["actual_status"] in ("verified", "verified_with_caveats")
    ]
    tot_c = sum(r["cite_count"] for r in rows)
    return {
        "config": mode,
        "candidate_commit": commit,
        "questions_sha256": frozen["questions_sha256"],
        "effective_config": {
            "LLM_PROVIDER": eff_p,
            "LLM_MODEL": eff_m,
            "LLM_ENABLED": eff_e,
        },
        "ingest": ingest,
        "metrics": {
            "numerical_accuracy": {
                "hits": sum(r["num_correct"] for r in num_qs),
                "total": len(num_qs),
            },
            "answer_coverage": {"hits": len(answered_num), "total": len(num_qs)},
            "accuracy_among_answered": {
                "hits": sum(r["num_correct"] for r in answered_num),
                "total": len(answered_num),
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
        "rows": rows,
    }


def _run_rag_baseline(
    questions: list[dict],
    frozen: dict,
    pdf_docs: dict[str, pymupdf.Document],
) -> dict:
    _load_dotenv_if_needed()
    api_key = os.environ.get("LLM_API_KEY", "")
    model = "gemini-3.5-flash-lite"
    assert api_key, "LLM_API_KEY required for Config C RAG baseline"
    qm = QuotaManager()
    subset = [q for q in questions if q["id"] in RAG_SUBSET_IDS]
    rows = []
    latencies = []
    for q in subset:
        chunks = _bm25_pages(pdf_docs, q["doc_keys"], q["question"], top_k=5)
        ctx = "\n\n".join(f"[{dk} PDF page {pg}]\n{txt}" for dk, pg, txt in chunks)
        prompt = (
            "You are a financial QA assistant. Answer ONLY from the provided excerpts. "
            'Return JSON with keys: {"status": "answered"|"refused", "numeric_value": number|null, '
            '"unit": string|null, "cited_pages": [int], "answer": string}. '
            "Express monetary values in base currency units (e.g. $84,039 million = 84039000000) "
            "or percentages as numbers (e.g. 22.07).\n\n"
            f"Question: {q['question']}\n\nExcerpts:\n{ctx}"
        )
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0,
                "maxOutputTokens": 512,
            },
        }
        t0 = time.perf_counter()
        parsed = None
        error = None
        from_cache = False
        try:
            data, from_cache = qm.gemini_generate(
                api_key=api_key, model=model, body=body, timeout=25.0
            )
            txt = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(txt)
        except (httpx.HTTPError, ValueError, KeyError, IndexError, RuntimeError) as exc:
            error = f"{type(exc).__name__}: {exc}"
        lat_ms = round((time.perf_counter() - t0) * 1000, 1)
        latencies.append(lat_ms)

        is_refusal = q["expected_status"] == "insufficient_evidence"
        correct = False
        unsupported = False
        cite_correct = False
        if parsed and not error:
            if is_refusal:
                correct = (
                    parsed.get("status") == "refused"
                    or parsed.get("numeric_value") is None
                )
                unsupported = (
                    parsed.get("status") == "answered"
                    and parsed.get("numeric_value") is not None
                )
            else:
                val = parsed.get("numeric_value")
                tol = (
                    "0.05"
                    if q["expected_unit"] in {"%", "pp", "ratio"}
                    else str(max(Decimal(q["tolerance"] or "0"), Decimal(1_000_000)))
                )
                correct = val is not None and _approx_equal(
                    str(val), q["expected_value"], tol
                )
                cited = set(parsed.get("cited_pages") or [])
                exp = set(q["expected_pages_1idx"])
                cite_correct = bool(cited and cited.issubset(exp))
                if not correct and parsed.get("status") == "answered":
                    unsupported = True
        rows.append(
            {
                "id": q["id"],
                "category": q["category"],
                "expected_status": q["expected_status"],
                "correct": correct,
                "unsupported_claim": unsupported,
                "cite_correct": cite_correct,
                "from_cache": from_cache,
                "error": error,
                "parsed": parsed,
                "latency_ms": lat_ms,
            }
        )
        print(
            f"[C] {q['id']} ok={correct} unsup={unsupported} cite={cite_correct} cache={from_cache} lat={lat_ms}ms",
            flush=True,
        )
    return {
        "config": "C_rag_baseline",
        "model": model,
        "candidate_commit": _git_head(),
        "questions_sha256": frozen["questions_sha256"],
        "subset_size": len(subset),
        "metrics": {
            "overall_correct": sum(r["correct"] for r in rows),
            "unsupported_claims": sum(r["unsupported_claim"] for r in rows),
            "cite_correct": sum(r["cite_correct"] for r in rows),
            "latency_ms": {
                "p50": round(_pct(latencies, 0.50), 1),
                "p95": round(_pct(latencies, 0.95), 1),
                "mean": round(statistics.mean(latencies), 1),
            },
        },
        "quota": qm.summary(),
        "rows": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", choices=["A", "B", "C"], required=True)
    ap.add_argument("--out-suffix", default="")
    args = ap.parse_args()

    frozen = json.loads(FROZEN_PATH.read_text(encoding="utf-8"))
    _verify_frozen_digests(frozen)
    questions = [
        json.loads(line)
        for line in QS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    pdf_docs = {
        key: pymupdf.open(CANDIDATES_DIR / info["filename"])
        for key, info in frozen["filings"].items()
    }

    if args.config in ("A", "B"):
        out = _run_finproof(args.config, questions, frozen, pdf_docs)
    else:
        out = _run_rag_baseline(questions, frozen, pdf_docs)

    out_name = f"results_config_{args.config}{args.out_suffix}.json"
    out_path = HERE / out_name
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("SAVED:", out_path)
    print("METRICS:", json.dumps(out["metrics"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
