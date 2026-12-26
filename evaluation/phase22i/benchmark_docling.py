"""Phase 22I isolated benchmark: pretrained Docling (TableFormer) on the exact same PDF slices.

Runs inside D:\\FinProof\\.venv-docling (CPU inference, zero training, zero AI API calls).
Reads evaluation/phase22i/results_pymupdf_baseline.json for exact page slices and PyMuPDF metrics.
Measures actual peak resident memory (RSS) including child processes via psutil.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import psutil

ROOT = Path(r"D:\FinProof\FinProof-phase22i")
BASE_PATH = ROOT / "evaluation" / "phase22i" / "results_pymupdf_baseline.json"
OUT_PATH = ROOT / "evaluation" / "phase22i" / "results_docling_vs_pymupdf.json"

_NUM_RE = re.compile(
    r"^\(?[$€£]?\s*\d{1,3}(?:,\d{3})*(?:\.\d+)?\)?$|^\(?\d+(?:\.\d+)?\)?$"
)
_HEADING_PATTERNS: list[tuple[str, str]] = [
    ("cash_flow", "statementsofcashflows"),
    ("cash_flow", "statementofcashflows"),
    ("cash_flow", "statementofcashflow"),
    ("cash_flow", "cashflowstatement"),
    ("balance", "balancesheets"),
    ("balance", "balancesheet"),
    ("balance", "statementoffinancialposition"),
    ("balance", "consolidatedfinancialposition"),
    ("income", "statementsofoperations"),
    ("income", "statementofoperations"),
    ("income", "statementsofincome"),
    ("income", "statementofincome"),
    ("income", "statementsofearnings"),
    ("income", "incomestatement"),
]


class RSSMonitor:
    """Polls actual resident memory (RSS) of this process + all child processes."""

    def __init__(self, interval_s: float = 0.05) -> None:
        self._proc = psutil.Process(os.getpid())
        self._interval = interval_s
        self._stop = threading.Event()
        self.baseline_rss_mb = self._current_rss_mb()
        self.peak_rss_mb = self.baseline_rss_mb
        self._thread: threading.Thread | None = None

    def _current_rss_mb(self) -> float:
        total = 0
        try:
            total += self._proc.memory_info().rss
            for child in self._proc.children(recursive=True):
                try:
                    total += child.memory_info().rss
                except psutil.Error:
                    pass
        except psutil.Error:
            pass
        return total / (1024 * 1024)

    def _run(self) -> None:
        while not self._stop.is_set():
            cur = self._current_rss_mb()
            self.peak_rss_mb = max(self.peak_rss_mb, cur)
            time.sleep(self._interval)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> float:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        self.peak_rss_mb = max(self.peak_rss_mb, self._current_rss_mb())
        return round(self.peak_rss_mb, 2)


def _norm_num(text: str) -> str:
    return re.sub(r"[\s\u00a0\u2009\u202f$€£]", "", text).strip()


def _detect_heading(text: str) -> str | None:
    condensed = re.sub(r"[^a-z]+", "", text[:1500].lower())
    for kind, key in _HEADING_PATTERNS:
        if key in condensed:
            return kind
    return None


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


def _run_docling_page(converter: Any, spec: dict[str, Any]) -> dict[str, Any]:
    page_w, page_h = spec["page_w"], spec["page_h"]
    t0 = time.perf_counter()
    res = converter.convert(spec["slice_path"])
    doc = res.document
    elapsed = time.perf_counter() - t0

    md = doc.export_to_markdown()
    detected_kind = _detect_heading(md)
    curr, scale = _detect_currency_scale(md)

    tables = list(getattr(doc, "tables", []) or [])
    numeric_cells = 0
    valid_bboxes = 0
    total_bboxes = 0
    merged_header_cells = 0
    row_section_cells = 0
    all_values: set[str] = set()
    sample_rows: list[str] = []

    for tbl in tables:
        data = getattr(tbl, "data", None)
        cells = getattr(data, "table_cells", []) if data else []
        by_row: dict[int, list[str]] = {}
        for cell in cells:
            txt = (getattr(cell, "text", "") or "").strip()
            r0 = getattr(cell, "start_row_offset_idx", 0)
            rspan = getattr(cell, "row_span", 1) or 1
            cspan = getattr(cell, "col_span", 1) or 1
            if (getattr(cell, "column_header", False) or r0 <= 1) and (
                rspan > 1 or cspan > 1
            ):
                merged_header_cells += 1
            if getattr(cell, "row_section", False):
                row_section_cells += 1
            by_row.setdefault(r0, []).append(txt)
            nv = _norm_num(txt)
            if nv:
                all_values.add(nv)
                for tok in txt.split():
                    nt = _norm_num(tok)
                    if nt:
                        all_values.add(nt)
            if _NUM_RE.match(nv):
                numeric_cells += 1
            bbox_obj = getattr(cell, "bbox", None)
            total_bboxes += 1
            if bbox_obj is not None:
                l, r = float(bbox_obj.l), float(bbox_obj.r)
                t, b = float(bbox_obj.t), float(bbox_obj.b)
                y0, y1 = min(t, b), max(t, b)
                if 0 <= l < r <= page_w + 5 and 0 <= y0 < y1 <= page_h + 5:
                    valid_bboxes += 1
        for r_idx in sorted(by_row)[:6]:
            if len(sample_rows) < 5:
                row_str = " | ".join(x for x in by_row[r_idx][:5] if x)
                if row_str:
                    sample_rows.append(row_str)

    texts = list(getattr(doc, "texts", []) or [])
    footnote_items = [
        t
        for t in texts
        if str(getattr(t, "label", "")).lower() in ("footnote", "caption")
    ]
    heading_items = [
        getattr(t, "text", "")
        for t in texts
        if "header" in str(getattr(t, "label", "")).lower()
        or "title" in str(getattr(t, "label", "")).lower()
    ]
    table_periods = sorted(
        set(re.findall(r"\b20[12]\d\b", " ".join(sample_rows) + " " + md[:1500])),
        reverse=True,
    )
    anchor_hits = sum(1 for a in spec["anchors"] if _norm_num(a) in all_values)

    return {
        "elapsed_s": round(elapsed, 3),
        "heading_kind": detected_kind,
        "heading_match": (detected_kind == spec["kind"])
        if spec["kind"] != "note_table"
        else None,
        "docling_headings": heading_items[:4],
        "periods": table_periods[:4],
        "currency": curr,
        "scale": scale,
        "tables_detected": len(tables),
        "numeric_cells": numeric_cells,
        "merged_header_cells": merged_header_cells,
        "row_section_cells": row_section_cells,
        "valid_bboxes": valid_bboxes,
        "total_bboxes": total_bboxes,
        "footnote_caption_items": len(footnote_items),
        "anchor_hits": anchor_hits,
        "anchor_total": len(spec["anchors"]),
        "sample_rows": sample_rows,
    }


def main() -> int:
    import docling
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
    from docling.document_converter import DocumentConverter, PdfFormatOption

    base = json.loads(BASE_PATH.read_text(encoding="utf-8"))
    pages = base["pages"]

    mon = RSSMonitor(interval_s=0.05)
    mon.start()
    print(f"Docling version: {getattr(docling, '__version__', 'unknown')}", flush=True)
    print(f"Baseline RSS: {mon.baseline_rss_mb:.1f} MB", flush=True)

    t_init = time.perf_counter()
    opts = PdfPipelineOptions()
    opts.do_ocr = False
    opts.do_table_structure = True
    opts.table_structure_options.mode = TableFormerMode.ACCURATE
    opts.table_structure_options.do_cell_matching = True
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
    )
    init_s = round(time.perf_counter() - t_init, 2)

    combined: list[dict[str, Any]] = []
    cold_plus_first_s = 0.0
    for idx, spec in enumerate(pages):
        t0 = time.perf_counter()
        dl_res = _run_docling_page(converter, spec)
        if idx == 0:
            cold_plus_first_s = round(time.perf_counter() - t0 + init_s, 2)
        combined.append({**spec, "docling": dl_res})
        print(
            f"[Docling] {spec['id']}: heading={dl_res['heading_kind']} "
            f"tables={dl_res['tables_detected']} num={dl_res['numeric_cells']} "
            f"merged_hdr={dl_res['merged_header_cells']} sec={dl_res['row_section_cells']} "
            f"anchors={dl_res['anchor_hits']}/{dl_res['anchor_total']} "
            f"bbox={dl_res['valid_bboxes']}/{dl_res['total_bboxes']} "
            f"t={dl_res['elapsed_s']}s",
            flush=True,
        )

    peak_rss_mb = mon.stop()

    def _agg(key: str) -> dict[str, Any]:
        h_hits = sum(1 for r in combined if r[key]["heading_match"] is True)
        h_tot = sum(1 for r in combined if r[key]["heading_match"] is not None)
        a_hits = sum(r[key]["anchor_hits"] for r in combined)
        a_tot = sum(r[key]["anchor_total"] for r in combined)
        vb = sum(r[key]["valid_bboxes"] for r in combined)
        tb = sum(r[key]["total_bboxes"] for r in combined)
        times = [r[key]["elapsed_s"] for r in combined]
        return {
            "heading_match": f"{h_hits}/{h_tot}",
            "anchor_recall": f"{a_hits}/{a_tot}",
            "valid_bboxes": f"{vb}/{tb}",
            "total_time_s": round(sum(times), 3),
            "mean_page_s": round(sum(times) / len(times), 3),
            "warm_mean_page_s": round(sum(times[1:]) / max(1, len(times) - 1), 3),
        }

    out = {
        "docling_version": getattr(docling, "__version__", "unknown"),
        "mode": "CPU, do_ocr=False, TableFormerMode.ACCURATE, do_cell_matching=True",
        "device_ram_gb": round(psutil.virtual_memory().total / (1024**3), 2),
        "cpu_count": psutil.cpu_count(logical=True),
        "baseline_rss_mb": round(mon.baseline_rss_mb, 2),
        "pymupdf_peak_rss_mb": base["pymupdf_peak_rss_mb"],
        "docling_peak_rss_mb": peak_rss_mb,
        "docling_cold_start_plus_first_page_s": cold_plus_first_s,
        "summary": {
            "pymupdf": base["summary"],
            "docling": _agg("docling"),
        },
        "pages": combined,
    }
    OUT_PATH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("SAVED:", OUT_PATH)
    print("SUMMARY:", json.dumps(out["summary"], indent=2))
    print(
        f"PEAK RSS: PyMuPDF={base['pymupdf_peak_rss_mb']} MB | Docling={peak_rss_mb} MB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
