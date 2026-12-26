"""Phase 22O live Azure + Supabase end-to-end acceptance test.

Uses a dedicated disposable session (configured via `FINPROOF_TEST_SESSION`) and ONLY
deletes documents created by this script. Never touches existing production data.
"""

from __future__ import annotations

import ast
import json
import os
import sys
import time
from pathlib import Path

import httpx

BASE_URL = os.getenv(
    "FINPROOF_API_URL",
    "https://finproof-backend.greenpebble-206bceae.uaenorth.azurecontainerapps.io",
)
RENDER_URL = os.getenv("FINPROOF_FALLBACK_URL", "https://finproof.onrender.com")
SESSION = os.getenv("FINPROOF_TEST_SESSION", "disposable-test-session")
OTHER_SESSION = os.getenv("FINPROOF_OTHER_SESSION", "disposable-other-session")
REPO_ROOT = Path(__file__).resolve().parents[2]
PDF_PATH = REPO_ROOT / "datasets" / "reports" / "apple-10k.pdf"
OUT_PATH = Path(__file__).resolve().parent / "acceptance_results.json"


def main() -> int:
    results: dict = {
        "base_url": BASE_URL,
        "session": "REDACTED_DISPOSABLE_SESSION",
        "checks": {},
        "latencies_ms": {},
    }
    created_doc_ids: list[str] = []
    hdr = {"X-Session-Id": SESSION}
    other_hdr = {"X-Session-Id": OTHER_SESSION}

    with httpx.Client(timeout=120.0) as client:
        # 1. Health & Readiness (Supabase PostgreSQL SELECT 1)
        t0 = time.perf_counter()
        rh = client.get(f"{BASE_URL}/health")
        results["latencies_ms"]["health_cold_or_warm"] = round(
            (time.perf_counter() - t0) * 1000, 1
        )
        results["checks"]["health"] = {"status_code": rh.status_code, "body": rh.json()}

        t0 = time.perf_counter()
        rr = client.get(f"{BASE_URL}/health/ready")
        results["latencies_ms"]["ready"] = round((time.perf_counter() - t0) * 1000, 1)
        results["checks"]["ready"] = {"status_code": rr.status_code, "body": rr.json()}
        if rh.status_code != 200 or rr.status_code != 200:
            raise RuntimeError(
                f"Health/ready failed: {rh.status_code} / {rr.status_code}"
            )

        # 2. CORS preflight
        rc = client.options(
            f"{BASE_URL}/ask",
            headers={
                "Origin": "https://finproof-one.vercel.app",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type,X-Session-Id",
            },
        )
        results["checks"]["cors"] = {
            "status_code": rc.status_code,
            "allow_origin": rc.headers.get("access-control-allow-origin"),
        }

        # 3. Upload PDF -> Private Supabase Storage + Ingestion
        t0 = time.perf_counter()
        with PDF_PATH.open("rb") as fh:
            up = client.post(
                f"{BASE_URL}/documents",
                headers=hdr,
                files={"file": ("apple-10k-p22o-test.pdf", fh, "application/pdf")},
            )
        results["latencies_ms"]["upload_request"] = round(
            (time.perf_counter() - t0) * 1000, 1
        )
        up_json = up.json()
        print(
            f"UPLOAD HTTP={up.status_code} keys={list(up_json.keys())} status={up_json.get('status')}",
            flush=True,
        )
        if up.status_code not in (200, 201, 202):
            raise RuntimeError(f"Upload failed: {up.status_code} {up_json}")
        doc_id = up_json["document_id"]
        created_doc_ids.append(doc_id)

        try:
            # Poll until ready (up to 180s)
            t_poll = time.perf_counter()
            doc_status = up_json.get("status")
            doc_meta = up_json
            while (
                doc_status not in ("ready", "failed", "error")
                and (time.perf_counter() - t_poll) < 180
            ):
                time.sleep(3.0)
                list_r = client.get(f"{BASE_URL}/documents", headers=hdr)
                list_r.raise_for_status()
                doc_meta = next(
                    (d for d in list_r.json() if d.get("document_id") == doc_id),
                    doc_meta,
                )
                doc_status = doc_meta.get("status")
                print(
                    f"  poll status={doc_status} elapsed={round(time.perf_counter() - t_poll, 1)}s",
                    flush=True,
                )
            results["latencies_ms"]["ingest_total"] = round(
                (time.perf_counter() - t_poll) * 1000, 1
            )
            results["checks"]["ingest"] = {
                "document_id": doc_id,
                "status": doc_status,
                "company": doc_meta.get("company"),
                "fiscal_year": doc_meta.get("fiscal_year"),
                "page_count": doc_meta.get("page_count"),
                "currency": doc_meta.get("currency"),
            }
            print(
                f"INGEST status={doc_status} elapsed_ms={results['latencies_ms']['ingest_total']}",
                flush=True,
            )
            if doc_status != "ready":
                raise RuntimeError(f"Ingestion did not reach ready: {doc_meta}")

            # 4. Private Supabase PDF download via API (auth session succeeds, other session 404)
            dl_ok = client.get(f"{BASE_URL}/documents/{doc_id}/pdf", headers=hdr)
            dl_other = client.get(
                f"{BASE_URL}/documents/{doc_id}/pdf", headers=other_hdr
            )
            results["checks"]["supabase_pdf_download"] = {
                "owner_status": dl_ok.status_code,
                "owner_bytes": len(dl_ok.content),
                "owner_is_pdf": dl_ok.content.startswith(b"%PDF"),
                "other_session_status": dl_other.status_code,
            }

            # 5. Cross-session isolation on document status
            iso_meta = client.get(
                f"{BASE_URL}/documents/{doc_id}/status", headers=other_hdr
            )
            results["checks"]["cross_session_isolation"] = {
                "other_session_doc_status": iso_meta.status_code,
            }

            # 6. Questions: direct, adaptive unfamiliar raw label, multi-hop, Python export, citations, refusals
            questions = [
                ("direct_revenue", "What was Apple's revenue in FY2026?", "verified"),
                (
                    "direct_assets",
                    "What were Apple's total assets in FY2026?",
                    "verified",
                ),
                (
                    "direct_ocf",
                    "What was Apple's operating cash flow in FY2026?",
                    "verified",
                ),
                (
                    "unfamiliar_raw_label",
                    "What was Apple's vendor non-trade receivables in FY2026?",
                    "verified",
                ),
                (
                    "multihop_op_margin",
                    "What was Apple's operating margin in FY2026?",
                    "verified",
                ),
                (
                    "multihop_rev_growth",
                    "What was Apple's revenue growth in FY2026 compared with FY2025?",
                    "verified",
                ),
                (
                    "refusal_wrong_company",
                    "What was Moderna's revenue in FY2026?",
                    "insufficient_evidence",
                ),
                (
                    "refusal_currency_fx",
                    "What was Apple's FY2026 revenue in EUR?",
                    "insufficient_evidence",
                ),
                (
                    "refusal_legal_advice",
                    "Should Apple settle its pending litigation?",
                    "insufficient_evidence",
                ),
            ]
            qa_results = {}
            for key, q, expected_status in questions:
                t0 = time.perf_counter()
                ar = client.post(
                    f"{BASE_URL}/ask",
                    headers=hdr,
                    json={"question": q, "document_ids": [doc_id]},
                )
                lat = round((time.perf_counter() - t0) * 1000, 1)
                results["latencies_ms"][f"ask_{key}"] = lat
                body = (
                    ar.json()
                    if ar.headers.get("content-type", "").startswith("application/json")
                    else {"raw": ar.text[:300]}
                )
                cites = body.get("citations") or []
                first_cite = cites[0] if cites else {}
                py_code = (
                    body.get("python_code")
                    or body.get("python")
                    or (body.get("calculation") or {}).get("python_code")
                    or (body.get("calculation") or {}).get("python")
                )
                py_valid = None
                if py_code:
                    try:
                        ast.parse(py_code)
                        py_valid = True
                    except SyntaxError:
                        py_valid = False
                # Check formula/calculation operands for Python template export reproducibility
                calc = body.get("calculation") or {}
                qa_results[key] = {
                    "http": ar.status_code,
                    "status": body.get("status"),
                    "expected_status": expected_status,
                    "answer": body.get("answer"),
                    "response_keys": sorted(body.keys()),
                    "citation_count": len(cites),
                    "first_citation_page": first_cite.get("page")
                    or first_cite.get("page_number"),
                    "first_citation_has_bbox": bool(
                        first_cite.get("bbox") or first_cite.get("box")
                    ),
                    "has_calculation": bool(calc),
                    "has_python_code": bool(py_code),
                    "python_ast_valid": py_valid,
                    "latency_ms": lat,
                    "pass": ar.status_code == 200
                    and body.get("status") == expected_status,
                }
                print(
                    f"QA {key}: http={ar.status_code} status={body.get('status')} "
                    f"cites={len(cites)} bbox={bool(first_cite.get('bbox') or first_cite.get('box'))} "
                    f"calc={bool(calc)} py={py_valid} lat={lat}ms",
                    flush=True,
                )
            results["checks"]["qa"] = qa_results

            # 7. Render fallback still alive
            rr_fb = client.get(f"{RENDER_URL}/health", timeout=45.0)
            results["checks"]["render_fallback"] = {
                "status_code": rr_fb.status_code,
                "body": rr_fb.json(),
            }
        finally:
            # 8. Cleanup ONLY documents created by this test script
            cleanup = {}
            for cid in created_doc_ids:
                dr = client.delete(f"{BASE_URL}/documents/{cid}", headers=hdr)
                chk = client.get(f"{BASE_URL}/documents/{cid}/status", headers=hdr)
                cleanup[cid] = {
                    "delete_http": dr.status_code,
                    "post_delete_status_http": chk.status_code,
                }
                print(
                    f"CLEANUP {cid}: delete={dr.status_code} status_after={chk.status_code}",
                    flush=True,
                )
            results["checks"]["cleanup"] = cleanup

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"SAVED={OUT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
