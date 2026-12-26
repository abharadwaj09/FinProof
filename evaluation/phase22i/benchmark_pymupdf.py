"""Shared benchmark page spec and PyMuPDF baseline runner (runs in FinProof .venv)."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pymupdf

ROOT = Path(r"D:\FinProof\FinProof-phase22i")
EVAL_ROOT = Path(r"D:\FinProof\FinProof\evaluation")
OUT_PATH = ROOT / "evaluation" / "phase22i" / "results_pymupdf_baseline.json"

sys.path.insert(0, str(ROOT / "backend"))

from app.extraction import aligned_rows, grid_rows, grids, locate, periods  # noqa: E402
from app.metrics import parse_value  # noqa: E402

BENCHMARK_PAGES: list[dict[str, Any]] = [
    {
        "id": "spot_income",
        "pdf": str(EVAL_ROOT / "phase22g" / "candidates" / "spotify_20f.pdf"),
        "page": 104,
        "kind": "income",
        "expected_currency": "EUR",
        "expected_scale": "millions",
        "expected_periods": ["2018", "2017", "2016"],
        "anchors": ["5,259", "4,090", "2,952", "(78)"],
        "note": "Fragmented heading 'Consolidated statem ent of operations', IFRS EUR millions",
    },
    {
        "id": "spot_cashflow",
        "pdf": str(EVAL_ROOT / "phase22g" / "candidates" / "spotify_20f.pdf"),
        "page": 108,
        "kind": "cash_flow",
        "expected_currency": "EUR",
        "expected_scale": "millions",
        "expected_periods": ["2018", "2017", "2016"],
        "anchors": ["(78)", "(1,235)", "(539)"],
        "note": "Fragmented heading 'Consolidated statem ent of cash flows', IFRS EUR millions",
    },
    {
        "id": "intc_income",
        "pdf": str(EVAL_ROOT / "phase22g" / "candidates" / "intel_10k.pdf"),
        "page": 75,
        "kind": "income",
        "expected_currency": "USD",
        "expected_scale": "millions",
        "expected_periods": ["2023", "2022", "2021"],
        "anchors": ["54,228", "63,054", "79,024", "1,675"],
        "note": "Intel 'Net revenue' terminology, USD millions",
    },
    {
        "id": "intc_cashflow",
        "pdf": str(EVAL_ROOT / "phase22g" / "candidates" / "intel_10k.pdf"),
        "page": 78,
        "kind": "cash_flow",
        "expected_currency": "USD",
        "expected_scale": "millions",
        "expected_periods": ["2023", "2022", "2021"],
        "anchors": ["11,144", "4,827", "5,865", "7,847", "11,128"],
        "note": "Intel 'Additions to property, plant and equipment', USD millions",
    },
    {
        "id": "pep_income",
        "pdf": str(EVAL_ROOT / "phase22g" / "candidates" / "pepsico_10k.pdf"),
        "page": 62,
        "kind": "income",
        "expected_currency": "USD",
        "expected_scale": "millions",
        "expected_periods": ["2024", "2023", "2022"],
        "anchors": ["91,854", "91,471", "86,392"],
        "note": "PepsiCo Consolidated Statement of Income",
    },
    {
        "id": "pep_cashflow",
        "pdf": str(EVAL_ROOT / "phase22g" / "candidates" / "pepsico_10k.pdf"),
        "page": 64,
        "kind": "cash_flow",
        "expected_currency": "USD",
        "expected_scale": "millions",
        "expected_periods": ["2024", "2023", "2022"],
        "anchors": ["9,626", "9,155", "8,978", "3,160", "(3,321)"],
        "note": "PepsiCo Consolidated Statement of Cash Flows ('Capital spending')",
    },
    {
        "id": "pg_earnings",
        "pdf": str(EVAL_ROOT / "phase22c" / "candidates" / "pg_10k.pdf"),
        "page": 37,
        "kind": "income",
        "expected_currency": "USD",
        "expected_scale": "millions",
        "expected_periods": ["2024", "2023", "2022"],
        "anchors": ["84,039", "82,006", "80,187"],
        "note": "P&G Consolidated Statements of Earnings",
    },
    {
        "id": "pg_note10_debt",
        "pdf": str(EVAL_ROOT / "phase22c" / "candidates" / "pg_10k.pdf"),
        "page": 62,
        "kind": "note_table",
        "expected_currency": "USD",
        "expected_scale": "millions",
        "expected_periods": ["2024", "2023"],
        "anchors": ["3,838", "3,951", "3,327", "6,236", "7,191", "10,229"],
        "note": "P&G Note 10 Short-Term and Long-Term Debt / Commercial Paper disclosure",
    },
    {
        "id": "ul_income",
        "pdf": str(EVAL_ROOT / "phase22c" / "candidates" / "unilever-2024.pdf"),
        "page": 140,
        "kind": "income",
        "expected_currency": "EUR",
        "expected_scale": "millions",
        "expected_periods": ["2024", "2023", "2022"],
        "anchors": ["60,761", "59,604", "60,073"],
        "note": "Unilever IFRS Consolidated income statement, EUR million, thin spaces",
    },
    {
        "id": "ul_cashflow",
        "pdf": str(EVAL_ROOT / "phase22c" / "candidates" / "unilever-2024.pdf"),
        "page": 143,
        "kind": "cash_flow",
        "expected_currency": "EUR",
        "expected_scale": "millions",
        "expected_periods": ["2024", "2023", "2022"],
        "anchors": ["6,369", "7,140", "8,269", "2,500"],
        "note": "Unilever IFRS Consolidated cash flow statement, EUR million",
    },
    {
        "id": "ko_income",
        "pdf": str(EVAL_ROOT / "phase19b" / "candidates" / "coca-cola-2024-ars.pdf"),
        "page": 63,
        "kind": "income",
        "expected_currency": "USD",
        "expected_scale": "millions",
        "expected_periods": ["2024", "2023", "2022"],
        "anchors": ["47,061", "45,754", "43,004"],
        "note": "Coca-Cola Consolidated Statements of Income (baseline already strong)",
    },
    {
        "id": "cat_balance",
        "pdf": str(EVAL_ROOT / "phase19b" / "candidates" / "caterpillar-2024-10k.pdf"),
        "page": 61,
        "kind": "balance",
        "expected_currency": "USD",
        "expected_scale": "millions",
        "expected_periods": ["2024", "2023"],
        "anchors": ["6,889", "6,978", "9,282", "9,310", "9,565", "9,510"],
        "note": "Caterpillar Consolidated Financial Position (hierarchical balance sheet)",
    },
]

_NUM_RE = re.compile(r"^\(?[$€£]?\s*\d{1,3}(?:,\d{3})*(?:\.\d+)?\)?$|^\(?\d+(?:\.\d+)?\)?$")


def _norm_num(text: str) -> str:
    return re.sub(r"[\s\u00a0\u2009\u202f$€£]", "", text).strip()


def _detect_currency_scale(text: str) -> tuple[str | None, str | None]:
    low = text.lower()
    curr = None
    if "€" in text or re.search(r"\beur(?:os?)?\b", low):
        curr = "EUR"
    elif "£" in text or re.search(r"\bgbp|pounds?\b", low):
        curr = "GBP"
    elif "$" in text or re.search(r"\busd|dollars?\b", low):
        curr = "USD"
    scale = None
    if re.search(r"\b(?:in\s+)?millions?\b|\beur\s+million\b|€\s*millions?\b", low):
        scale = "millions"
    elif re.search(r"\b(?:in\s+)?thousands?\b", low):
        scale = "thousands"
    elif re.search(r"\b(?:in\s+)?billions?\b", low):
        scale = "billions"
    return curr, scale


def _get_rss_mb() -> float:
    """Best-effort RSS measurement without requiring psutil in base venv."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(pmc)
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
            return pmc.PeakWorkingSetSize / (1024 * 1024)
    return 0.0


def main() -> int:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="finproof_p22i_slices_"))
    results: list[dict[str, Any]] = []
    for spec in BENCHMARK_PAGES:
        dest = tmpdir / f"{spec['id']}.pdf"
        src = pymupdf.open(spec["pdf"])
        out_pdf = pymupdf.open()
        out_pdf.insert_pdf(src, from_page=spec["page"], to_page=spec["page"])
        rect = out_pdf[0].rect
        w, h = float(rect.width), float(rect.height)
        out_pdf.save(dest)
        out_pdf.close()
        src.close()

        t0 = time.perf_counter()
        doc = pymupdf.open(dest)
        page = doc[0]
        text = page.get_text("text")
        detected_kind = locate(text)
        header_periods = periods(page)
        parsed_rows: list[list[tuple[str, list[float] | None]]] = []
        if header_periods:
            bottom = max(p[1] for p in header_periods)
            parsed_rows = list(aligned_rows(page, header_periods, bottom))
        if not parsed_rows:
            tbls = grids(page, 0.0)
            for tbl in tbls:
                for row in grid_rows(tbl):
                    parsed_rows.append(
                        [
                            (str(cell_txt or "").strip(), list(bbox) if bbox else None)
                            for cell_txt, bbox in row
                        ]
                    )
        doc.close()
        elapsed = time.perf_counter() - t0

        numeric_cells = 0
        valid_bboxes = 0
        total_bboxes = 0
        all_values: set[str] = set()
        sample_rows: list[str] = []
        for row in parsed_rows:
            if not row:
                continue
            label = row[0][0]
            cells = row[1:]
            if len(sample_rows) < 5 and label:
                sample_rows.append(f"{label}: {[c[0] for c in cells[:4]]}")
            for val_txt, bbox in cells:
                nv = _norm_num(val_txt)
                if nv:
                    all_values.add(nv)
                if parse_value(val_txt) is not None or _NUM_RE.match(nv):
                    numeric_cells += 1
                total_bboxes += 1
                if bbox and len(bbox) == 4:
                    x0, y0, x1, y1 = bbox
                    if 0 <= x0 < x1 <= w + 5 and 0 <= y0 < y1 <= h + 5:
                        valid_bboxes += 1

        curr, scale = _detect_currency_scale(text)
        anchor_hits = sum(1 for a in spec["anchors"] if _norm_num(a) in all_values)
        res = {
            "id": spec["id"],
            "pdf": Path(spec["pdf"]).name,
            "page_index": spec["page"],
            "slice_path": str(dest),
            "page_w": round(w, 2),
            "page_h": round(h, 2),
            "kind": spec["kind"],
            "note": spec["note"],
            "anchors": spec["anchors"],
            "expected_currency": spec["expected_currency"],
            "expected_scale": spec["expected_scale"],
            "expected_periods": spec["expected_periods"],
            "pymupdf": {
                "elapsed_s": round(elapsed, 4),
                "heading_kind": detected_kind,
                "heading_match": (detected_kind == spec["kind"]) if spec["kind"] != "note_table" else None,
                "periods": [p[2] for p in header_periods] if header_periods else [],
                "currency": curr,
                "scale": scale,
                "rows_extracted": len(parsed_rows),
                "numeric_cells": numeric_cells,
                "valid_bboxes": valid_bboxes,
                "total_bboxes": total_bboxes,
                "anchor_hits": anchor_hits,
                "anchor_total": len(spec["anchors"]),
                "sample_rows": sample_rows,
            },
        }
        results.append(res)
        print(
            f"[PyMuPDF] {spec['id']}: heading={detected_kind} rows={len(parsed_rows)} "
            f"num={numeric_cells} anchors={anchor_hits}/{len(spec['anchors'])} "
            f"bbox={valid_bboxes}/{total_bboxes} t={elapsed:.4f}s",
            flush=True,
        )

    peak_ws_mb = round(_get_rss_mb(), 2)
    h_hits = sum(1 for r in results if r["pymupdf"]["heading_match"] is True)
    h_tot = sum(1 for r in results if r["pymupdf"]["heading_match"] is not None)
    a_hits = sum(r["pymupdf"]["anchor_hits"] for r in results)
    a_tot = sum(r["pymupdf"]["anchor_total"] for r in results)
    vb = sum(r["pymupdf"]["valid_bboxes"] for r in results)
    tb = sum(r["pymupdf"]["total_bboxes"] for r in results)
    times = [r["pymupdf"]["elapsed_s"] for r in results]

    out = {
        "slice_dir": str(tmpdir),
        "pymupdf_peak_rss_mb": peak_ws_mb,
        "summary": {
            "heading_match": f"{h_hits}/{h_tot}",
            "anchor_recall": f"{a_hits}/{a_tot}",
            "valid_bboxes": f"{vb}/{tb}",
            "total_time_s": round(sum(times), 4),
            "mean_page_s": round(sum(times) / len(times), 4),
        },
        "pages": results,
    }
    OUT_PATH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("SAVED:", OUT_PATH)
    print("SUMMARY:", json.dumps(out["summary"], indent=2))
    print(f"PEAK WORKING SET (RSS): {peak_ws_mb} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
