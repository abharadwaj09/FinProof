"""Verify units, periods and source evidence independently of the interpreter."""

import re
from collections import defaultdict
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from decimal import Decimal, DecimalException
from pathlib import Path

import pymupdf

from app.calculation_engine.parser import Call, Const
from app.metrics import parse_value
from app.models import Fact
from app.pipeline import _pdf_lock

from .recompute import recompute_steps
from .temporal import (
    annual_operating_cash_flow_ratio,
    annual_purchases,
    annual_stock_flow,
    combined_day_anchor,
)


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class Sources:
    errors: dict[str, str]
    captions: dict[int, str]
    doc_captions: dict[tuple[str, int], str] = field(default_factory=dict)

    def caption_for(self, fact: Fact) -> str:
        did = getattr(fact, "document_id", "") or ""
        if (did, fact.pdf_page_index) in self.doc_captions:
            return self.doc_captions[(did, fact.pdf_page_index)]
        return self.captions.get(fact.pdf_page_index, "")

    def check(self, rows: list[Fact]) -> Check:
        for f in rows:
            if f.fact_id in self.errors:
                return Check("source_text", False, self.errors[f.fact_id])
        return Check("source_text", True, f"Matched {len(rows)} PDF cells.")


PDFSource = Path | AbstractContextManager[Path]
PDF_ERRORS = (OSError, RuntimeError, ValueError, TypeError, IndexError, AssertionError)

_D_NOTE_WORD = re.compile(
    r"^(?:Note|NOTE)\s+(?P<num>[1-9]\d?(?:\.\d{1,2}){0,2})(?:\s*[–—:\-.]\s+|\s+)(?P<title>[A-Z][A-Z0-9 ,&/’'()–—-]{2,95})$"
    r"|^(?:Note|NOTE)\s+(?P<num2>[1-9]\d?(?:\.\d{1,2}){0,2})\s*[–—:\-.]\s+(?P<title2>.+)$"
)
_D_NOTE_DEC = re.compile(r"^(?P<num>\d+\.\d+(?:\.\d+)?)\s+(?P<title>[A-Z][^\n]{2,90})$")
_D_NOTE_INT = re.compile(
    r"^(?P<num>[1-9]\d?)\.\s+(?P<title>[A-Z][A-Za-z0-9 ,&/’'()-]{2,85})$"
)
_D_SCALE_RE = re.compile(
    r"\((?:dollars?\s+)?(?:in\s+)?(thousands|millions|billions|crore|lakhs?)\b|"
    r"\b(?:in\s+|(?:₹|inr|\$|usd)\s*)(thousands|millions|billions|crore)\b",
    re.IGNORECASE,
)
_D_CONCEPT_HINTS: dict[str, tuple[str, ...]] = {
    "iphone_revenue": ("iphone",),
    "mac_revenue": ("mac",),
    "ipad_revenue": ("ipad",),
    "wearables_revenue": ("wearable",),
    "services_revenue": ("service",),
    "raw_materials_inventory": ("raw material",),
    "goods_in_process_inventory": ("goods in process", "work in process"),
    "finished_goods_inventory": ("finished good",),
    "income_taxes_payable": ("income taxes payable",),
    "deferred_tax_assets": ("deferred tax asset",),
    "term_debt_principal": ("term debt",),
    "total_term_debt": ("term debt",),
    "bank_cash_balances": ("deposit account", "balances with banks"),
    "pretax_income_foreign": ("foreign",),
}


def _parse_pdf_note_heading(line: str) -> str | None:
    s = " ".join(line.split())
    if len(s) < 5 or len(s) > 120:
        return None
    low = s.lower()
    if any(
        p in low
        for p in (
            " for further",
            " for more information",
            " see ",
            " refer to",
            " included in",
            " are as follows",
        )
    ):
        return None
    if m := _D_NOTE_WORD.match(s):
        num = m.group("num") or m.group("num2")
        title = (m.group("title") or m.group("title2") or "").strip()
        if title.endswith(".") and "inc." not in low and "etc." not in low:
            return None
        return num
    if m := _D_NOTE_DEC.match(s):
        return m.group("num")
    if m := _D_NOTE_INT.match(s):
        t = m.group("title").strip()
        if not t.endswith(".") and not re.match(r"^(?:19|20)\d\d\b", s):
            return m.group("num")
    return None


def _pdf_note_markers_on_page(page) -> list[tuple[float, float, str]]:
    blocks = page.get_text("blocks", sort=True)
    markers: list[tuple[float, float, str]] = []
    for blk_idx, blk in enumerate(blocks):
        lines = [ln.strip() for ln in blk[4].splitlines() if ln.strip()]
        for ln_idx, line in enumerate(lines):
            num = _parse_pdf_note_heading(line)
            if not num and re.fullmatch(
                r"(?:NOTE|Note)\s+[1-9]\d?(?:\.\d{1,2}){0,2}[.:]?", line
            ):
                next_line = None
                if ln_idx + 1 < len(lines):
                    next_line = lines[ln_idx + 1]
                elif blk_idx + 1 < len(blocks):
                    nxt_lines = [
                        ln.strip()
                        for ln in blocks[blk_idx + 1][4].splitlines()
                        if ln.strip()
                    ]
                    if nxt_lines and abs(blocks[blk_idx + 1][1] - blk[3]) < 40:
                        next_line = nxt_lines[0]
                if next_line:
                    num = _parse_pdf_note_heading(f"{line} {next_line}")
            if num:
                markers.append((blk[1], blk[0], num))
                break
    return markers


def _active_pdf_note_for_cell(pdf, page, index: int, box: pymupdf.Rect) -> str | None:
    """Independently determine active note number at (page, box) from PDF blocks."""
    mid_x = (page.rect * page.derotation_matrix).width * 0.46
    markers = _pdf_note_markers_on_page(page)
    has_two_cols = any(m[1] >= mid_x for m in markers) and any(
        m[1] < mid_x for m in markers
    )
    if has_two_cols and box.x0 >= mid_x:
        right = [m for m in markers if m[1] >= mid_x and m[0] <= box.y0 + 4.0]
        if right:
            return right[-1][2]
        left = [m for m in markers if m[1] < mid_x]
        if left:
            return left[-1][2]
    else:
        cand = [
            m
            for m in markers
            if (not has_two_cols or m[1] < mid_x) and m[0] <= box.y0 + 4.0
        ]
        if cand:
            return cand[-1][2]
    # Continuation page: walk backwards through preceding note pages in the PDF.
    for p_idx in range(index - 1, max(-1, index - 9), -1):
        prev = pdf.load_page(p_idx)
        prev_markers = _pdf_note_markers_on_page(prev)
        if prev_markers:
            best = max(
                prev_markers, key=lambda m: (m[1] > prev.rect.width * 0.45, m[0])
            )
            return best[2]
    return None


def _pdf_disclosure_caption(pdf, page, index: int, box: pymupdf.Rect) -> str:
    """Extract independent PDF caption (currency & scale) without trusting DB qualifiers."""
    words = page.get_text("words", sort=True)
    # Local caption near table (220pt above box to 40pt below box for subheaders)
    local_words = [
        w
        for w in words
        if box.y0 - 220
        <= w[1]
        <= min((page.rect * page.derotation_matrix).height, box.y0 + 40)
    ]
    local_txt = " ".join(w[4] for w in local_words)
    page_lines = page.get_text().splitlines()
    page_top = " ".join(page_lines[:15])
    # Include the page's own printed unit footer (e.g., "Amounts in millions of dollars...")
    # when it explicitly declares a reporting scale.
    page_footer_raw = " ".join(page_lines[-5:])
    page_footer = page_footer_raw if _D_SCALE_RE.search(page_footer_raw) else ""
    combined = f"{page_top} {local_txt} {page_footer}".strip()
    if _D_SCALE_RE.search(combined) and (
        "$" in combined
        or "₹" in combined
        or re.search(r"\b(?:usd|inr|dollars?|rupees|crore)\b", combined, re.IGNORECASE)
    ):
        return combined.lower()
    # Continuation page without repeated scale header: pull from active note start page only
    for p_idx in range(index - 1, max(-1, index - 7), -1):
        prev_txt = pdf.load_page(p_idx).get_text()
        if _D_SCALE_RE.search(prev_txt):
            # Take snippet near last note heading / top of continuation
            snippet = " ".join(prev_txt.split()[:220])
            return f"{snippet} {combined}".lower()
        if any(_parse_pdf_note_heading(line) for line in prev_txt.splitlines()[:25]):
            break
    return combined.lower()


def _verify_disclosure_cell_semantics(
    pdf, page, index: int, source_text: str, f, box: pymupdf.Rect
) -> str | None:
    """Independently validate note, row label, fiscal period/maturity bucket, gross/net, and scope."""
    # 1. Explicit standalone page must not claim consolidated scope
    if f.scope == "consolidated" and (
        re.search(r"\bstandalone\b", source_text[:700], re.IGNORECASE)
        and not re.search(r"\bconsolidated\b", source_text[:700], re.IGNORECASE)
    ):
        return f"Standalone disclosure mislabeled as consolidated for {f.fact_id}."

    # 2. Note number verification on PDF (supporting multi-page note continuations)
    note_num = getattr(f, "note_number", None)
    if note_num:
        pdf_note = _active_pdf_note_for_cell(pdf, page, index, box)
        if pdf_note != note_num:
            return f"Note mismatch for {f.fact_id}: PDF indicates Note {pdf_note or 'none'}, claimed Note {note_num}."

    words = page.get_text("words", sort=True)
    cell_cy = (box.y0 + box.y1) / 2
    cell_cx = (box.x0 + box.x1) / 2

    # 3. Left-of-cell row label verification on PDF Y-band (including wrapped line directly above)
    row_words = [
        w
        for w in words
        if abs(((w[1] + w[3]) / 2) - cell_cy) <= 6.5 and w[0] < box.x0 + 1.0
    ]
    row_line = " ".join(w[4] for w in row_words).lower()
    if len(row_words) < 2:
        wrap_words = [
            w
            for w in words
            if (box.y0 - 12.0) <= ((w[1] + w[3]) / 2) < (box.y0 - 1.0) and w[0] < box.x0
        ]
        row_plus_wrap = " ".join(w[4] for w in [*wrap_words, *row_words]).lower()
    else:
        row_plus_wrap = row_line
    exp_label = (getattr(f, "row_label", None) or f.metric_raw or "").strip()
    is_horiz_mat = exp_label.lower() == "maturity principal"

    if exp_label and not is_horiz_mat:
        if "gross" in exp_label.lower() and "gross" not in row_plus_wrap:
            return f"Gross/net qualifier mismatch for {f.fact_id}."
        if (
            "net" in exp_label.lower()
            and "gross" not in exp_label.lower()
            and "gross" in row_plus_wrap
            and "net" not in row_plus_wrap
        ):
            return f"Gross schedule mislabeled as net for {f.fact_id}."
        toks = [
            t
            for t in re.findall(r"[a-z0-9]+", exp_label.lower())
            if len(t) >= 2
            and t not in {"and", "the", "of", "in", "to", "for", "at", "net", "total"}
        ]
        if not toks:
            toks = re.findall(r"[a-z0-9]+", exp_label.lower())
        pdf_toks = set(re.findall(r"[a-z0-9]+", row_plus_wrap))
        matched = sum(1 for t in toks if t in pdf_toks)
        if toks and matched / len(toks) < 0.6:
            return f"Row label mismatch for {f.fact_id}: PDF row text does not match {exp_label!r}."

    m_norm = f.metric_normalized or ""
    if m_norm in _D_CONCEPT_HINTS and not any(
        kw in row_plus_wrap for kw in _D_CONCEPT_HINTS[m_norm]
    ):
        return (
            f"Metric concept mismatch for {f.fact_id}: "
            "PDF row does not mention expected concept."
        )

    # 4. Period / Column / Maturity bucket alignment against PDF
    period = f.period or ""
    yr_match = re.fullmatch(r"(?:FY)?(20\d\d)", period)
    if m_norm.startswith("debt_maturity_"):
        suffix = m_norm.removeprefix("debt_maturity_")
        if suffix.lower() != period.lower():
            return f"Maturity bucket mismatch for {f.fact_id}: {m_norm} vs period {period}."

    # Check if row itself starts with vertical maturity year ("2027 $ 9,991" or "Thereafter")
    row_first = row_words[0][4].lower() if row_words else ""
    if re.fullmatch(r"20\d\d|thereafter", row_first):
        if period.lower() != row_first:
            return f"Maturity row period mismatch for {f.fact_id}: PDF row is {row_first}, claimed {period}."
    else:
        # Look for closest table header band above box containing >= 2 year/maturity column headers
        above = [
            w
            for w in words
            if w[3] <= box.y0 + 2.0 and w[1] >= max(0.0, box.y0 - 460.0)
        ]
        hdr_bands: list[list[tuple]] = []
        for w in sorted(above, key=lambda item: (-item[1], item[0])):
            if not hdr_bands or abs(w[1] - hdr_bands[-1][0][1]) > 4.0:
                hdr_bands.append([])
            hdr_bands[-1].append(w)
        matched_header_col: str | None = None
        for b_i, band in enumerate(hdr_bands):
            yr_toks = [
                w
                for w in band
                if re.fullmatch(r"(?:FY)?20\d\d|thereafter|after", w[4], re.IGNORECASE)
            ]
            # Handle 2-line Indian header "As at March 31," / next line "2025"
            if (
                len(yr_toks) == 1
                and b_i > 0
                and re.search(
                    r"\b(?:as at|year ended|march 31)\b",
                    " ".join(w[4] for w in band),
                    re.IGNORECASE,
                )
            ):
                lower_yr = [
                    w
                    for w in hdr_bands[b_i - 1]
                    if re.fullmatch(r"(?:FY)?20\d\d", w[4], re.IGNORECASE)
                ]
                yr_toks.extend(lower_yr)
            band_txt = " ".join(w[4] for w in band).strip()
            if (
                len(yr_toks) >= 2
                and not any(w[4].endswith("%") or w[4] in {"$", "₹"} for w in band)
                and not re.search(r"20\d\d\s*[–—-]\s*20\d\d", band_txt)
                and len(band) <= 14
            ):
                nearest_yr = min(
                    yr_toks, key=lambda w: abs(((w[0] + w[2]) / 2) - cell_cx)
                )
                matched_header_col = nearest_yr[4].upper().lstrip("FY")
                break
            if (
                len(yr_toks) == 1
                and len(band) <= 4
                and re.fullmatch(
                    r"(?:(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2},?\s+)?(?:fy\s*)?20\d\d",
                    band_txt,
                    re.IGNORECASE,
                )
            ):
                matched_header_col = yr_toks[0][4].upper().lstrip("FY")
                break
        cont_page = (getattr(f, "qualifiers", None) or {}).get("continued_from_page")
        if yr_match:
            target_yr = yr_match.group(1)
            if (
                matched_header_col is None
                and isinstance(cont_page, int)
                and 0 <= cont_page < index
            ):
                prev_pg = pdf.load_page(cont_page)
                prev_words = prev_pg.get_text("words", sort=True)
                p_bands: list[list[tuple]] = []
                for pw in sorted(prev_words, key=lambda item: (-item[1], item[0])):
                    if not p_bands or abs(pw[1] - p_bands[-1][0][1]) > 4.0:
                        p_bands.append([])
                    p_bands[-1].append(pw)
                for band in p_bands:
                    yr_toks = [
                        w
                        for w in band
                        if re.fullmatch(
                            r"(?:FY)?20\d\d|thereafter|after", w[4], re.IGNORECASE
                        )
                    ]
                    if len(yr_toks) >= 2 and not any(
                        w[4].endswith("%") or w[4] in {"$", "₹"} for w in band
                    ):
                        nearest_yr = min(
                            yr_toks, key=lambda w: abs(((w[0] + w[2]) / 2) - cell_cx)
                        )
                        matched_header_col = nearest_yr[4].upper().lstrip("FY")
                        break
            if matched_header_col is None:
                return f"Could not verify PDF column header period {period} for {f.fact_id}."
            if matched_header_col != target_yr:
                return f"Period column mismatch for {f.fact_id}: PDF column is {matched_header_col}, claimed {period}."
        elif period.lower() == "thereafter" and matched_header_col not in {
            "THEREAFTER",
            "AFTER",
        }:
            return f"Thereafter maturity column mismatch for {f.fact_id}."

    if getattr(f, "restated", False):
        col_top = hdr_bands[-1][0][1] if hdr_bands else box.y0
        col_super = " ".join(
            w[4]
            for w in words
            if max(0.0, col_top - 48.0) <= w[1] <= box.y0
            and abs(((w[0] + w[2]) / 2) - cell_cx) <= 65.0
        ).lower()
        if not re.search(r"\b(?:restated|revised)\b", col_super) and not re.search(
            r"\brestat(?:ed|ement)\b", source_text[:900], re.IGNORECASE
        ):
            return f"Restated tag for {f.fact_id} is unsupported by PDF header text."

    return None


def read_sources(path: PDFSource, rows: list[Fact]) -> Sources:
    """Read each referenced page once per request, keeping failures cell-local."""
    grouped = defaultdict(list)
    unreadable = "PDF or page could not be read."
    errors = {f.fact_id: unreadable for f in rows}
    captions = {}
    for f in rows:
        grouped[f.pdf_page_index].append(f)
    try:
        source = nullcontext(path) if isinstance(path, Path) else path
        with source as local, _pdf_lock, pymupdf.open(local) as pdf:
            for index, cells in grouped.items():
                if not 0 <= index < pdf.page_count:
                    continue
                try:
                    page = pdf.load_page(index)
                    source_text = page.get_text()
                    header = [s.strip() for s in source_text.splitlines() if s.strip()][
                        :10
                    ]
                    captions[index] = " ".join(header).lower()
                    if any(
                        (getattr(c, "extraction_method", "") or "")
                        == "pymupdf.disclosures.v1"
                        for c in cells
                    ):
                        # Build independent caption strictly from PDF text (no qualifier trust).
                        discl_cells = [
                            c
                            for c in cells
                            if getattr(c, "extraction_method", "")
                            == "pymupdf.disclosures.v1"
                        ]
                        ref_box = pymupdf.Rect(discl_cells[0].bbox)
                        captions[index] = _pdf_disclosure_caption(
                            pdf, page, index, ref_box
                        )
                    if any(
                        (getattr(c, "extraction_method", "") or "")
                        == "pymupdf.disclosures.narrative.v1"
                        for c in cells
                    ):
                        narr_cells = [
                            c
                            for c in cells
                            if getattr(c, "extraction_method", "")
                            == "pymupdf.disclosures.narrative.v1"
                        ]
                        nb = pymupdf.Rect(narr_cells[0].bbox)
                        line_clip = pymupdf.Rect(
                            0,
                            max(0.0, nb.y0 - 24),
                            (page.rect * page.derotation_matrix).width,
                            min(
                                (page.rect * page.derotation_matrix).height, nb.y1 + 24
                            ),
                        )
                        narr_cap = " ".join(
                            page.get_text("text", clip=line_clip).split()
                        ).lower()
                        if not re.search(
                            r"\b(?:thousands?|millions?|billions?)\b",
                            captions.get(index, ""),
                        ):
                            captions[index] = (
                                f"{captions.get(index, '')} {narr_cap}".strip()
                            )
                    if "₹" in source_text and not any(
                        getattr(c, "extraction_method", "") == "pymupdf.disclosures.v1"
                        for c in cells
                    ):
                        captions[index] = " ".join(
                            page.get_text(sort=True).split()[:150]
                        ).lower()
                    if "$" in source_text:
                        captions[index] += " $"
                except PDF_ERRORS:
                    continue
                for f in cells:
                    try:
                        box = pymupdf.Rect(f.bbox)
                        if box.is_empty or not (
                            page.rect * page.derotation_matrix
                        ).contains(box):
                            errors[f.fact_id] = "Invalid source box."
                            continue
                        words = page.get_text("words", clip=box, sort=True)
                        text = " ".join(" ".join(w[4] for w in words).split())
                        if text and text == " ".join(f.raw_text.split()):
                            if (
                                f.extraction_method or ""
                            ) == "pymupdf.disclosures.narrative.v1":
                                note_num = getattr(f, "note_number", None)
                                if note_num:
                                    pdf_note = _active_pdf_note_for_cell(
                                        pdf, page, index, box
                                    )
                                    if pdf_note != note_num:
                                        errors[f.fact_id] = (
                                            f"Note mismatch for {f.fact_id}: PDF indicates Note {pdf_note or 'none'}, claimed Note {note_num}."
                                        )
                                        continue
                            elif (f.extraction_method or "").startswith(
                                "pymupdf.disclosures"
                            ):
                                cap_cell = _pdf_disclosure_caption(
                                    pdf, page, index, box
                                )
                                if not valid_unit(f, cap_cell):
                                    errors[f.fact_id] = (
                                        f"PDF caption unit/scale mismatch for {f.fact_id}."
                                    )
                                    continue
                                sem_err = _verify_disclosure_cell_semantics(
                                    pdf, page, index, source_text, f, box
                                )
                                if sem_err:
                                    errors[f.fact_id] = sem_err
                                    continue
                            errors.pop(f.fact_id, None)
                        else:
                            errors[f.fact_id] = f"Source mismatch for {f.fact_id}."
                    except PDF_ERRORS:
                        continue
    except PDF_ERRORS:
        return Sources({f.fact_id: unreadable for f in rows}, {})
    return Sources(errors, captions)


def valid_unit(f, caption):
    if not f.value.is_finite() or parse_value(f.raw_text) != f.value or f.scale <= 0:
        return False
    if f.fact_type in {"monetary", "per_share"} and not re.fullmatch(
        "[A-Z]{3}", f.currency or ""
    ):
        return False
    if (f.extraction_method or "").startswith("pymupdf.disclosures"):
        # Use strictly the PDF-derived caption passed by read_sources; never trust f.qualifiers["caption"].
        target_cap = caption
        if f.currency == "INR":
            return (
                f.fact_type == "monetary"
                and f.scale == 10000000
                and bool(re.search(r"(?:₹|inr).*?crore\b|\bcrore\b", target_cap))
                and not re.search(r"usd|\$", target_cap)
            )
        if f.fact_type in {"monetary", "per_share"}:
            if f.currency == "EUR":
                if not re.search(r"€|\beur\b|\beuros?\b", target_cap) or re.search(
                    r"\$|\busd\b|£|\bgbp\b|₹|\binr\b", target_cap
                ):
                    return False
            elif f.currency == "GBP":
                if not re.search(r"£|\bgbp\b|\bpounds?\b", target_cap) or re.search(
                    r"\$|\busd\b|€|\beur\b|₹|\binr\b", target_cap
                ):
                    return False
            else:
                has_explicit_usd = bool(
                    re.search(
                        r"\busd\b|\bu\.?s\.?\s*dollars?\b|\bunited\s+states\s+dollars?\b",
                        target_cap,
                        re.IGNORECASE,
                    )
                )
                has_foreign_dollar = bool(
                    re.search(
                        r"\b(?:cad|aud|canadian|australian)\b|\bcad\$|\baud\$",
                        target_cap,
                        re.IGNORECASE,
                    )
                )
                has_bare_dollar = bool(
                    re.search(r"\$|\bdollars?\b", target_cap, re.IGNORECASE)
                )
                has_other_currency = bool(
                    re.search(
                        r"\b(?:inr|crore|lakh|eur|euros?|gbp|pounds?)\b|[₹€£]",
                        target_cap,
                        re.IGNORECASE,
                    )
                )
                if (
                    f.currency != "USD"
                    or (has_foreign_dollar and not has_explicit_usd)
                    or (
                        has_other_currency
                        and not (
                            has_explicit_usd
                            or (has_bare_dollar and not has_foreign_dollar)
                        )
                    )
                    or not (
                        has_explicit_usd
                        or has_bare_dollar
                        or re.search(r"millions?|thousands?|billions?", target_cap)
                    )
                ):
                    return False
        if f.fact_type in {"percent", "ratio", "per_share"}:
            return f.scale == 1
        match = re.search(r"\b(thousands?|millions?|billions?)\b", target_cap)
        return (
            match is not None
            and f.scale
            == {
                "thousand": 1000,
                "million": 1000000,
                "billion": 1000000000,
            }[match[1].rstrip("s")]
        )
    if f.currency == "INR":
        return (
            f.fact_type == "monetary"
            and f.scale == 10000000
            and bool(re.search(r"(?:₹|inr)\s*crore\b", caption))
            and not re.search(r"usd|\$", caption)
        )
    if f.fact_type in {"monetary", "per_share"}:
        if f.currency == "EUR":
            if re.search(r"\b(?:usd|gbp|cad|aud|inr|crore|lakh)\b|[$£₹]", caption):
                return False
        elif f.currency == "GBP":
            if re.search(r"\b(?:usd|eur|cad|aud|inr|crore|lakh)\b|[$€₹]", caption):
                return False
        elif f.currency != "USD" or re.search(
            r"\b(?:cad|aud|eur|gbp|inr|canadian|australian|crore|lakh)\b|[₹€£]", caption
        ):
            return False
    extracted = (f.extraction_method or "").startswith("pymupdf.")
    if extracted and f.fact_type in {"per_share", "monetary"}:
        if f.currency == "EUR" and not re.search(r"€|\beur\b|\beuros?\b", caption):
            return False
        if f.currency == "GBP" and not re.search(r"£|\bgbp\b|\bpounds?\b", caption):
            return False
        if f.currency == "USD" and not re.search(r"\$|\busd\b|dollars?", caption):
            return False
    if f.fact_type in {"percent", "ratio", "per_share"}:
        return f.scale == 1
    if (
        f.fact_type == "count"
        and "shares" in caption
        and len(re.findall(r"\b(?:thousands?|millions?|billions?)\b", caption)) > 1
    ):
        caption = caption.partition("shares")[2]
    match = re.search(r"\b(thousands?|millions?|billions?)\b", caption)
    return (
        (not match and not extracted)
        or match is not None
        and f.scale
        == {"thousand": 1000, "million": 1000000, "billion": 1000000000}[
            match[1].rstrip("s")
        ]
    )


def same_period(rows):
    return (
        len({f.period for f in rows}) == 1
        and len({f.period_end_date for f in rows if f.period_end_date is not None}) <= 1
        and len({f.period_start_date for f in rows if f.period_start_date}) <= 1
    )


def valid_period(op, rows, child_calls=False, compatible_children=False):
    if any(
        not f.period
        or (
            f.period_start_date
            and f.period_end_date
            and f.period_start_date > f.period_end_date
        )
        for f in rows
    ):
        return False
    if op in {"percent_change", "cagr"}:
        a, b = rows
        if (
            not a.metric_normalized
            or a.metric_normalized != b.metric_normalized
            or a.period == b.period
            or a.period_type != b.period_type
        ):
            return False
        if op == "percent_change":
            return not (
                a.period_end_date
                and b.period_end_date
                and a.period_end_date == b.period_end_date
            )
        return bool(
            a.period_end_date
            and b.period_end_date
            and all(re.fullmatch(r"FY[0-9]{4}", f.period) for f in rows)
            and a.period_end_date.year < b.period_end_date.year
        )
    if op in {"ratio", "margin"}:
        return same_period(rows)
    if (
        child_calls
        and compatible_children
        and op in {"average", "subtract", "divide", "add"}
        and len({f.period_type for f in rows}) == 1
    ):
        return True
    if op == "add" and all(
        (getattr(f, "extraction_method", "") or "").startswith("pymupdf.disclosures")
        and (f.metric_normalized or "").startswith("debt_maturity_")
        and re.fullmatch(r"20\d\d", f.period or "")
        for f in rows
    ):
        return True
    return same_period(rows) or (
        op in {"average", "subtract", "divide", "add"}
        and bool(rows[0].metric_normalized)
        and len({f.metric_normalized for f in rows}) == 1
        and len({f.period_type for f in rows}) == 1
    )


def valid_scope(
    op,
    rows,
    child_calls=False,
    compatible_children=False,
    *,
    allow_restated: bool = False,
    aligned_stock_flow: bool = False,
):
    multi_doc = len({f.document_id for f in rows}) > 1
    if allow_restated:
        if (
            not multi_doc
            and len({(f.document_id, f.company, f.scope) for f in rows}) != 1
        ):
            return False
    elif (
        not multi_doc
        and len({(f.document_id, f.company, f.scope, f.restated) for f in rows}) != 1
    ):
        return False
    # Never treat 'unspecified' / 'disclosed' as affirmative accounting-basis compatibility
    # when comparing across distinct documents/companies; single-document basis is homogeneous.
    known_bases = {
        f.reporting_basis
        for f in rows
        if f.reporting_basis not in {"unspecified", "disclosed", None, ""}
    }
    if len(known_bases) > 1:
        return False
    if multi_doc and (
        len(known_bases) != 1
        or any(
            f.reporting_basis in {"unspecified", "disclosed", None, ""} for f in rows
        )
    ):
        return False
    if any(not f.scope or not f.statement for f in rows):
        return False
    # Temporal alignment does not waive issuer, scope, basis or restatement checks.
    if aligned_stock_flow and not multi_doc:
        return all(f.fact_type == "monetary" for f in rows)
    if (
        any(
            (getattr(f, "extraction_method", "") or "").startswith(
                "pymupdf.disclosures"
            )
            for f in rows
        )
        and op in {"add", "subtract", "margin", "ratio"}
        and all(f.fact_type == "monetary" for f in rows)
        and (
            same_period(rows)
            or (
                op == "add"
                and all(
                    (f.metric_normalized or "").startswith("debt_maturity_")
                    for f in rows
                )
            )
        )
    ):
        return True
    if len({(f.statement, f.section) for f in rows}) == 1:
        return True
    if (
        child_calls
        and compatible_children
        and op in {"average", "subtract", "divide", "add"}
    ):
        return True
    if (
        op in {"add", "subtract", "divide", "ratio", "margin"}
        and same_period(rows)
        and len(rows) >= 2
        and all(f.statement == "balance" and f.fact_type == "monetary" for f in rows)
    ):
        return True
    if (
        op in {"add", "subtract"}
        and same_period(rows)
        and len(rows) == 2
        and {f.metric_normalized for f in rows} == {"operating_cash_flow", "capex"}
    ):
        return True
    return (
        op in {"margin", "ratio"}
        and len(rows) >= 2
        and same_period(rows)
        and all(f.fact_type == "monetary" for f in rows)
    )


_CONST_DIMENSIONS: dict[tuple[str, str], tuple[str, str | None]] = {
    ("1", "scalar"): ("scalar", None),
    ("360", "days"): ("days", None),
    ("365", "days"): ("days", None),
}


def dimension(op, children):
    if None in children:
        return None
    a, b = children[:2]
    if op == "multiply":
        if {a[0], b[0]} == {"days", "ratio"}:
            return ("days", None)
        if a[0] == "ratio" and b[0] != "scalar":
            return b
        if b[0] == "ratio" and a[0] != "scalar":
            return a
        if {a[0], b[0]} == {"per_share", "count"}:
            return ("monetary", a[1] if a[0] == "per_share" else b[1])
        return None
    if op == "subtract" and a[0] == "scalar" and b[0] == "ratio":
        return ("ratio", None)
    if len(set(children)) != 1:
        return None
    if a[0] == "scalar":
        return None
    if op == "subtract" and a[0] in {"percent", "percentage_points"}:
        return ("percentage_points", None)
    if op in {"divide", "percent_change", "cagr"} and a[0] == "days":
        return None
    if op in {"ratio", "margin"} and a[0] != "monetary":
        return None
    if op in {"divide", "ratio"}:
        return ("ratio", None)
    if op in {"percent_change", "margin", "cagr"}:
        return ("percent", None)
    return a


def expected_units(dimension):
    kind, currency = dimension
    return {
        "monetary": ("currency", currency),
        "per_share": ("currency", f"{currency}/share"),
        "ratio": ("ratio", "ratio"),
        "percent": ("percent", "%"),
        "percentage_points": ("percent", "pp"),
        "count": ("number", "count"),
        "days": ("number", "days"),
        "scalar": ("number", "scalar"),
    }[kind]


def _skeleton(node, facts: dict[str, Fact]):
    if isinstance(node, Const):
        return ("const", node.value, node.unit)
    if isinstance(node, str):
        f = facts[node]
        return ("leaf", f.metric_normalized, f.statement)
    # Normalize FCF op difference when capex signs differ across sub-periods.
    op = node.op
    if (
        op in {"add", "subtract"}
        and len(node.args) == 2
        and all(isinstance(c, str) for c in node.args)
        and {facts[c].metric_normalized for c in node.args}
        == {"operating_cash_flow", "capex"}
    ):
        op = "fcf"
    return (op, tuple(_skeleton(child, facts) for child in node.args))


def _steps_match(expected_steps, recomputed_steps, valid_keys: set[str]) -> bool:
    if len(expected_steps) != len(recomputed_steps):
        return False
    seen_ids: set[str] = set()
    for raw_step, rec in zip(expected_steps, recomputed_steps, strict=True):
        if isinstance(raw_step, tuple) and len(raw_step) == 2:
            op, val_str = raw_step
            try:
                step_decimal = Decimal(str(val_str))
            except (DecimalException, ValueError, TypeError):
                return False
            if op != rec.op or step_decimal != rec.value:
                return False
            continue
        if isinstance(raw_step, dict):
            sid = raw_step.get("step_id")
            op = raw_step.get("op")
            inputs = raw_step.get("inputs")
            fact_ids = raw_step.get("fact_ids")
            depends_on = raw_step.get("depends_on")
            val_str = raw_step.get("value")
            unit = raw_step.get("unit")
            rtype = raw_step.get("result_type")
        elif hasattr(raw_step, "step_id"):
            sid = raw_step.step_id
            op = raw_step.op
            inputs = list(raw_step.inputs)
            fact_ids = list(raw_step.fact_ids)
            depends_on = list(raw_step.depends_on)
            val_str = raw_step.value
            unit = raw_step.unit
            rtype = raw_step.result_type
        else:
            return False
        if sid in seen_ids:
            return False
        seen_ids.add(sid)
        try:
            step_decimal = Decimal(str(val_str))
        except (DecimalException, ValueError, TypeError):
            return False
        exp_rtype, exp_unit = expected_units(rec.dimension)
        if (
            sid != rec.step_id
            or op != rec.op
            or list(inputs or []) != list(rec.inputs)
            or list(fact_ids or []) != list(rec.fact_ids)
            or list(depends_on or []) != list(rec.depends_on)
            or not set(rec.fact_ids) <= valid_keys
            or step_decimal != rec.value
            or rtype != exp_rtype
            or unit != exp_unit
        ):
            return False
    return True


def resolve_sources(
    path_or_resolver: PDFSource | Mapping[str, PDFSource] | Callable[[str], PDFSource],
    rows: list[Fact],
) -> Sources:
    """Resolve and verify every operand against its own originating PDF."""
    if not isinstance(path_or_resolver, Mapping) and (
        isinstance(path_or_resolver, (Path, str, AbstractContextManager))
        or not callable(path_or_resolver)
    ):
        src = read_sources(path_or_resolver, rows)
        for f in rows:
            did = getattr(f, "document_id", "") or ""
            if f.pdf_page_index in src.captions:
                src.doc_captions[(did, f.pdf_page_index)] = src.captions[
                    f.pdf_page_index
                ]
        return src
    grouped: dict[str, list[Fact]] = defaultdict(list)
    for f in rows:
        grouped[getattr(f, "document_id", "") or ""].append(f)
    errors: dict[str, str] = {}
    captions: dict[int, str] = {}
    doc_captions: dict[tuple[str, int], str] = {}
    for did, doc_rows in grouped.items():
        pdf_src = (
            path_or_resolver(did)
            if callable(path_or_resolver)
            else path_or_resolver[did]
        )
        part = read_sources(pdf_src, doc_rows)
        errors.update(part.errors)
        captions.update(part.captions)
        for pg_idx, cap in part.captions.items():
            doc_captions[(did, pg_idx)] = cap
    return Sources(errors=errors, captions=captions, doc_captions=doc_captions)


def _valid_cross_doc_period(
    op: str,
    rows: list[Fact],
    *,
    child_calls: bool = False,
    compatible_children: bool = False,
) -> bool:
    if len(rows) < 2 or any(
        not re.fullmatch(r"FY\d{4}", (f.period or "")) for f in rows
    ):
        return False
    if child_calls and compatible_children:
        return op in {"add", "subtract", "divide", "ratio", "percent_change"}
    if op == "cagr" and len(rows) == 2:
        # Cross-filing CAGR allowed only for same company across ascending fiscal years.
        return len({f.company for f in rows}) == 1 and rows[0].period < rows[1].period
    if op in {"add", "subtract", "percent_change", "divide", "ratio"}:
        # Footnote table cells default to period_type="annual"; allow matching footnote
        # balances against point-in-time balance sheet facts of the same concept.
        ptypes = {
            f.period_type
            for f in rows
            if getattr(f, "source_kind", "statement") != "footnote"
        }
        return len(ptypes) <= 1
    return False


def _equivalent_cross_doc_metric(metrics: set[str | None]) -> bool:
    if None in metrics:
        return False
    if len(metrics) == 1:
        return True
    rev_group = {
        "revenue",
        "net_sales_excluding_other_income",
        "revenue_from_operations",
        "sales_and_other_operating_revenue",
    }
    ni_group = {"net_income", "profit_for_the_year"}
    return metrics <= rev_group or metrics <= ni_group


def _valid_cross_doc_scope(
    op: str,
    rows: list[Fact],
    *,
    child_calls: bool = False,
    compatible_children: bool = False,
    allow_restated: bool = False,
) -> bool:
    if not rows:
        return False
    scopes = {f.scope for f in rows}
    if len(scopes) != 1 or not next(iter(scopes)):
        return False
    bases = {f.reporting_basis for f in rows}
    if len(bases) != 1 or any(
        b in {"unspecified", "disclosed", None, ""} for b in bases
    ):
        return False
    if not allow_restated and any(f.restated for f in rows):
        return False
    if len({f.company for f in rows}) > 1:
        if op in {"margin", "cagr"}:
            return False
        if child_calls and compatible_children:
            return op in {"add", "subtract", "divide", "ratio", "percent_change"}
        if op not in {"add", "subtract", "percent_change", "divide", "ratio"}:
            return False
        return _equivalent_cross_doc_metric({f.metric_normalized for f in rows})
    return True


def verify(
    tree: Call,
    facts: dict[str, Fact],
    path: PDFSource | Mapping[str, PDFSource] | Callable[[str], PDFSource],
    result: Decimal | None,
    *,
    sources: Sources | None = None,
    result_units: tuple[str, str] | None = None,
    expected_steps: list | None = None,
    allow_restated: bool = False,
) -> list[Check]:
    keys = list(dict.fromkeys(tree.references()))
    if not keys:
        return [
            Check(
                "operand_exists",
                False,
                "Calculation must reference at least one financial fact.",
            )
        ] + [
            Check(name, False, "Unavailable operand.")
            for name in (
                "source_text",
                "units",
                "period",
                "scope",
                "recomputation",
                "plausibility",
            )
        ]
    missing = [key for key in keys if key not in facts]
    checks = [
        Check(
            "operand_exists",
            not missing,
            "Missing operand." if missing else f"Found {len(keys)} operands.",
        )
    ]
    if missing:
        return checks + [
            Check(name, False, "Unavailable operand.")
            for name in (
                "source_text",
                "units",
                "period",
                "scope",
                "recomputation",
                "plausibility",
            )
        ]
    rows = [facts[k] for k in keys]
    evidence = sources or resolve_sources(path, rows)
    source = evidence.check(rows)
    checks.append(source)
    periods = True
    scopes = True

    def inspect(node):
        nonlocal periods, scopes
        if isinstance(node, Const):
            return _CONST_DIMENSIONS.get((node.value, node.unit))
        if isinstance(node, str):
            f = facts[node]
            return f.fact_type, f.currency
        child_dims = [inspect(child) for child in node.args]
        inputs = [facts[key] for key in node.references()]
        if not inputs:
            periods = False
            scopes = False
            return None
        has_calls = any(isinstance(child, Call) for child in node.args)
        stock_flow = annual_stock_flow(node, facts)
        purchases = annual_purchases(node, facts)
        closing_ratio = annual_operating_cash_flow_ratio(node, facts)
        day_combination = node.op in {"add", "subtract", "average"} and all(
            d == ("days", None) for d in child_dims
        )
        compat = False
        if has_calls:
            child_skels = [_skeleton(child, facts) for child in node.args]
            compat = (
                all(isinstance(child, Call) for child in node.args)
                and len(set(child_skels)) == 1
            )
            # Combining independently verified day-count sub-expressions (e.g. DIO + DSO - DPO)
            # is valid across distinct metrics/statements when all children produce days.
            if (
                not compat
                and day_combination
                and all(isinstance(child, Call) for child in node.args)
            ):
                compat = True
        if stock_flow.applicable:
            periods &= stock_flow.anchor is not None
        if closing_ratio.applicable:
            periods &= closing_ratio.anchor is not None
        if purchases.applicable:
            periods &= purchases.anchor is not None
        if day_combination:
            periods &= combined_day_anchor(node, facts) is not None
        if len({getattr(f, "document_id", "") for f in inputs}) > 1:
            periods &= _valid_cross_doc_period(
                node.op, inputs, child_calls=has_calls, compatible_children=compat
            )
            scopes &= _valid_cross_doc_scope(
                node.op,
                inputs,
                child_calls=has_calls,
                compatible_children=compat,
                allow_restated=allow_restated,
            )
        else:
            # A closed Const combined with a single Call introduces no new facts,
            # periods, scopes, or statements beyond what the child Call already verified.
            is_single_call_with_const = (
                len(node.args) == 2
                and sum(isinstance(child, Const) for child in node.args) == 1
                and sum(isinstance(child, Call) for child in node.args) == 1
                and None not in child_dims
                and (
                    (
                        node.op == "multiply"
                        and {child_dims[0][0], child_dims[1][0]} == {"days", "ratio"}
                    )
                    or (
                        node.op == "subtract"
                        and child_dims[0][0] == "scalar"
                        and child_dims[1][0] == "ratio"
                    )
                )
            )
            if not is_single_call_with_const:
                # These shapes have a dedicated, stricter period proof above.
                if not (
                    stock_flow.applicable
                    or closing_ratio.applicable
                    or purchases.applicable
                    or day_combination
                ):
                    periods &= valid_period(
                        node.op,
                        inputs,
                        child_calls=has_calls,
                        compatible_children=compat,
                    )
                scopes &= valid_scope(
                    node.op,
                    inputs,
                    child_calls=has_calls,
                    compatible_children=compat,
                    allow_restated=allow_restated,
                    aligned_stock_flow=(
                        stock_flow.anchor is not None
                        or closing_ratio.anchor is not None
                        or purchases.anchor is not None
                    ),
                )
        return dimension(node.op, child_dims)

    output = inspect(tree)
    units = output is not None and all(
        valid_unit(f, evidence.caption_for(f)) for f in rows
    )
    if units and result_units is not None:
        units = expected_units(output) == result_units
    calculated, recomputed_steps, warnings = recompute_steps(tree, facts)
    steps_match = expected_steps is None or _steps_match(
        expected_steps, recomputed_steps, set(keys)
    )
    exact = calculated is not None and calculated == result and steps_match
    checks.extend(
        [
            Check(
                "units",
                units,
                "Compatible units and scales."
                if units
                else "Check types, raw values, currency and scale.",
            ),
            Check(
                "period",
                periods,
                "Compatible periods."
                if periods
                else "Invalid periods or growth metrics.",
            ),
            Check(
                "scope",
                scopes,
                "Compatible scope and statements."
                if scopes
                else "Scope, statement or section mismatch.",
            ),
            Check(
                "recomputation",
                exact,
                "Exact match."
                if exact
                else "Independent result unavailable or different.",
            ),
            Check(
                "plausibility",
                not warnings and calculated is not None,
                " ".join(warnings)
                or (
                    "Within thresholds."
                    if calculated is not None
                    else "No result to assess."
                ),
            ),
        ]
    )
    return checks


def status(checks: list[Check]) -> str:
    if not checks:
        return "insufficient_evidence"
    # Plausibility is the only non-blocking warning. Every other check,
    # including the server-executed Python replay, is mandatory.
    blocking = [check for check in checks if check.name != "plausibility"]
    if not all(check.passed for check in blocking):
        return "insufficient_evidence"
    return (
        "verified_with_caveats"
        if any(not check.passed for check in checks if check.name == "plausibility")
        else "verified"
    )


def verify_lookup(
    fact: Fact, path: PDFSource, sources: Sources | None = None
) -> list[Check]:
    """Verify a single source without fabricating a binary calculation."""
    evidence = sources or read_sources(path, [fact])
    source, captions = evidence.check([fact]), evidence.captions
    units = valid_unit(fact, captions.get(fact.pdf_page_index, ""))
    period = valid_period("lookup", [fact])
    scope = valid_scope("lookup", [fact])
    return [
        Check("operand_exists", True, "Found one operand."),
        source,
        Check(
            "units",
            units,
            "Value and scale consistent."
            if units
            else "Check raw value, scale and currency.",
        ),
        Check("period", period, "Valid period." if period else "Invalid period."),
        Check(
            "scope",
            scope,
            "Known scope and statement." if scope else "Missing scope or statement.",
        ),
    ]
