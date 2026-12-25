"""Evaluate Phase 16C developer-visible cross-document benchmark fixtures (isolated local DB)."""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
QS_PATH = Path(__file__).resolve().parent / "dev_questions.jsonl"


def _make_synth_pdf(
    target: Path,
    *,
    company: str,
    title: str,
    unit_line: str,
    periods: list[tuple[str, str]],
    rows: list[tuple[str, list[str]]],
    basis_line: str | None,
    note_line: str | None = None,
) -> bytes:
    doc = pymupdf.open()
    cov = doc.new_page(width=612, height=792)
    cov.insert_text(
        (40, 50), "UNITED STATES SECURITIES AND EXCHANGE COMMISSION", fontsize=12
    )
    cov.insert_text((40, 72), "FORM 10-K", fontsize=12)
    cov.insert_text((40, 108), company, fontsize=12)
    cov.insert_text(
        (40, 126), "(Exact name of registrant as specified in its charter)", fontsize=10
    )
    if basis_line:
        cov.insert_text((40, 170), basis_line, fontsize=10)

    pg = doc.new_page(width=612, height=792)
    pg.insert_text((40, 48), company, fontsize=12)
    pg.insert_text((40, 68), title, fontsize=11)
    pg.insert_text((40, 84), unit_line, fontsize=10)
    xs = [315, 415, 505][: len(periods)]
    for x, (end_dt, yr) in zip(xs, periods, strict=True):
        pg.insert_text((x - 10, 98), end_dt, fontsize=9)
        pg.insert_text((x, 112), yr, fontsize=10)
    y = 136
    for label, vals in rows:
        pg.insert_text((40, y), label, fontsize=10)
        for x, v in zip(xs, vals, strict=True):
            pg.insert_text((x, y), v, fontsize=10)
        y += 20
    if note_line:
        pg.insert_text((40, y + 30), note_line, fontsize=10)
    pg.insert_text((40, 740), "Page 1", fontsize=9)
    data = doc.tobytes()
    doc.close()
    target.write_bytes(data)
    return data


def _synthetic_filings(tmp_dir: Path) -> dict[str, tuple[str, bytes]]:
    specs = {
        "synth_fy24": {
            "company": "Synth Corp",
            "title": "Consolidated Statements of Income",
            "unit_line": "(in USD millions)",
            "periods": [("September 30,", "2024"), ("September 30,", "2023")],
            "rows": [
                ("Revenue", ["$ 10,000", "9,000"]),
                ("Operating income", ["2,000", "1,710"]),
                ("Net income", ["1,500", "1,260"]),
            ],
            "basis_line": "Prepared in accordance with U.S. generally accepted accounting principles (GAAP).",
        },
        "synth_fy26": {
            "company": "Synth Corp",
            "title": "Consolidated Statements of Income",
            "unit_line": "(in USD millions)",
            "periods": [("September 30,", "2026"), ("September 30,", "2025")],
            "rows": [
                ("Revenue", ["$ 12,500", "11,000"]),
                ("Operating income", ["2,625", "2,200"]),
                ("Net income", ["1,950", "1,650"]),
            ],
            "basis_line": "Prepared in accordance with U.S. generally accepted accounting principles (GAAP).",
        },
        "synth_fy24_conflict": {
            "company": "Synth Corp",
            "title": "Consolidated Statements of Income",
            "unit_line": "(in USD millions)",
            "periods": [("September 30,", "2024"), ("September 30,", "2023")],
            "rows": [
                ("Revenue", ["$ 9,800", "8,900"]),
                ("Operating income", ["1,900", "1,650"]),
            ],
            "basis_line": "Prepared in accordance with U.S. generally accepted accounting principles (GAAP).",
        },
        "synth_thousands": {
            "company": "ScaleTest Corp",
            "title": "Consolidated Statements of Income",
            "unit_line": "(in USD thousands)",
            "periods": [("September 26,", "2026"), ("September 27,", "2025")],
            "rows": [
                ("Revenue", ["$ 2,500,000", "2,100,000"]),
                ("Net income", ["500,000", "400,000"]),
            ],
            "basis_line": "Prepared in accordance with U.S. generally accepted accounting principles (GAAP).",
        },
        "synth_gaap": {
            "company": "SynthGAAP Corp",
            "title": "Consolidated Statements of Income",
            "unit_line": "(in USD millions)",
            "periods": [("December 31,", "2025"), ("December 31,", "2024")],
            "rows": [
                ("Revenue", ["$ 5,000", "4,500"]),
                ("Operating income", ["1,000", "850"]),
            ],
            "basis_line": "Prepared in conformity with U.S. GAAP.",
        },
        "synth_ifrs": {
            "company": "SynthIFRS Corp",
            "title": "Consolidated Statements of Income",
            "unit_line": "(in USD millions)",
            "periods": [("December 31,", "2025"), ("December 31,", "2024")],
            "rows": [
                ("Revenue", ["$ 4,000", "3,800"]),
                ("Operating income", ["1,000", "900"]),
            ],
            "basis_line": "Prepared in accordance with International Financial Reporting Standards (IFRS).",
        },
        "synth_consolidated": {
            "company": "ScopeCo Consolidated",
            "title": "Consolidated Statements of Income",
            "unit_line": "(in USD millions)",
            "periods": [("December 31,", "2025"), ("December 31,", "2024")],
            "rows": [("Revenue", ["$ 2,000", "1,800"])],
            "basis_line": "Prepared in conformity with U.S. GAAP.",
        },
        "synth_standalone": {
            "company": "ScopeCo Standalone",
            "title": "Statements of Income",
            "unit_line": "(Parent Company-Only, in USD millions)",
            "periods": [("December 31,", "2025"), ("December 31,", "2024")],
            "rows": [("Revenue", ["$ 1,200", "1,100"])],
            "basis_line": "Prepared in conformity with U.S. GAAP.",
        },
        "synth_unspec_basis": {
            "company": "UnspecBasis Corp",
            "title": "Consolidated Statements of Income",
            "unit_line": "(in USD millions)",
            "periods": [("September 26,", "2026"), ("September 27,", "2025")],
            "rows": [("Revenue", ["$ 1,000", "900"])],
            "basis_line": "Financial summary report without stated basis.",
        },
    }
    out = {}
    for key, kw in specs.items():
        data = _make_synth_pdf(tmp_dir / f"{key}.pdf", **kw)
        out[key] = (kw["company"], data)
    return out


def evaluate_dev(out_path: Path | None = None) -> dict:
    qs = [
        json.loads(line)
        for line in QS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows_out = []
    with TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        os.environ.update(
            DATABASE_URL=f"sqlite:///{tmp}/eval16c.db",
            UPLOAD_DIR=tmp,
            STORAGE_BACKEND="local",
            PYTHON_DOTENV_DISABLED="1",
            SEED_ON_START="false",
            LLM_API_KEY="",
            LLM_PROVIDER="",
            LLM_MODEL="",
            MAX_UPLOAD_BYTES="25000000",
            ENABLE_DENSE_RETRIEVAL="true",
        )
        cfg = Config(str(ROOT / "backend/alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "backend/migrations"))
        command.upgrade(cfg, "head")
        synth = _synthetic_filings(tmp_path)
        with TestClient(create_app()) as client:
            h = {"X-Session-Id": "eval16c"}
            docs: dict[str, str] = {}
            needed_keys = {f for q in qs for f in q["filings"]}
            for f in sorted(needed_keys):
                if f in synth:
                    comp, data = synth[f]
                    fname = f"{f}.pdf"
                else:
                    comp = f
                    fname = f"{f}.pdf"
                    data = (ROOT / "datasets/reports" / fname).read_bytes()
                r = client.post(
                    "/documents",
                    headers=h,
                    files={"file": (fname, data, "application/pdf")},
                    data={"company": comp},
                )
                assert r.status_code == 202, (f, r.text)
                docs[f] = r.json()["document_id"]

            for q in qs:
                doc_ids = [docs[f] for f in q["filings"]]
                res = client.post(
                    "/ask",
                    headers=h,
                    json={"document_ids": doc_ids, "question": q["question"]},
                ).json()
                ok_status = res["status"] == q["expected_status"]
                ok_val = True
                if q.get("expected_value") is not None:
                    res_num = (res.get("result") or {}).get("value")
                    tol = Decimal(q.get("tolerance", "0"))
                    if res_num is None:
                        ok_val = False
                    else:
                        ok_val = (
                            abs(Decimal(res_num) - Decimal(q["expected_value"])) <= tol
                        )
                ok_unit = True
                if q.get("expected_unit"):
                    ok_unit = (res.get("result") or {}).get("unit") == q[
                        "expected_unit"
                    ]
                ok_quotes = True
                if q.get("expected_quote_substrings"):
                    hay = (
                        (res.get("narrative_answer") or "")
                        + " "
                        + res.get("answer", "")
                    ).lower()
                    ok_quotes = all(
                        sub.lower() in hay for sub in q["expected_quote_substrings"]
                    )
                ok_cites = True
                if q["expected_status"] == "verified":
                    if q.get("expected_value") is not None:
                        cites = res.get("citations") or []
                        ops = res.get("operands") or []
                        ok_cites = (
                            len(cites) == len(ops)
                            and len(cites) > 0
                            and {c["document_id"] for c in cites} <= set(doc_ids)
                        )
                    if q.get("expected_quote_substrings"):
                        claims = res.get("narrative_claims") or []
                        ok_cites = (
                            ok_cites
                            and len(claims) >= len(q["expected_quote_substrings"])
                            and all(c.get("verified") for c in claims)
                        )
                ok_fye = True
                if q.get("require_fye_disclosure"):
                    notes = (
                        " ".join(res.get("compatibility_notes") or [])
                        + " "
                        + res.get("answer", "")
                    )
                    ok_fye = "fiscal year-end dates" in notes.lower()

                ok = (
                    ok_status
                    and ok_val
                    and ok_unit
                    and ok_quotes
                    and ok_cites
                    and ok_fye
                )
                rows_out.append(
                    {
                        "id": q["id"],
                        "category": q["category"],
                        "ok": ok,
                        "status": res["status"],
                        "value": (res.get("result") or {}).get("value"),
                        "unit": (res.get("result") or {}).get("unit"),
                        "formula": res.get("formula"),
                        "answer": res.get("answer"),
                        "citations_docs": sorted(
                            {c["document_id"] for c in (res.get("citations") or [])}
                        ),
                        "compatibility_notes": res.get("compatibility_notes") or [],
                    }
                )
            client.app.state.engine.dispose()

    num_rows = [q for q in qs if q.get("expected_value") is not None]
    ref_rows = [q for q in qs if q["expected_status"] == "insufficient_evidence"]
    nar_rows = [q for q in qs if q.get("expected_quote_substrings")]
    passed_map = {r["id"]: r["ok"] for r in rows_out}
    summary = {
        "overall": f"{sum(r['ok'] for r in rows_out)}/{len(rows_out)}",
        "numerical": f"{sum(passed_map[q['id']] for q in num_rows)}/{len(num_rows)}",
        "refusals": f"{sum(passed_map[q['id']] for q in ref_rows)}/{len(ref_rows)}",
        "narrative_compare": f"{sum(passed_map[q['id']] for q in nar_rows)}/{len(nar_rows)}",
        "results": rows_out,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run Phase 16C dev benchmark.")
    parser.add_argument("--out", help="Optional --out JSON path")
    args = parser.parse_args()
    out_file = Path(args.out) if args.out else None
    report = evaluate_dev(out_file)
    for row in report["results"]:
        print(
            row["id"],
            row["category"],
            "ok=" + str(row["ok"]),
            "status=" + row["status"],
            "val=" + str(row["value"]),
            "unit=" + str(row["unit"]),
            flush=True,
        )
        if not row["ok"]:
            print("   FAIL ANSWER:", row["answer"], flush=True)
    print("SUMMARY:", {k: v for k, v in report.items() if k != "results"}, flush=True)
