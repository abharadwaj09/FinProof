"""Structured extraction of footnotes, disclosures, MD&A narratives, and statement links."""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from threading import Lock
from uuid import NAMESPACE_URL, uuid5

import pymupdf
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .footnotes import indexed_note_heading
from .footnotes import links as legacy_links
from .metrics import DASHES, normalize, parse_value
from .models import DisclosureItem, Document, Fact, FactDisclosureLink
from .storage import pdf_source

_DISCLOSURE_LOCKS: dict[str, Lock] = defaultdict(Lock)
_LOCKS_GUARD = Lock()

DISCLOSURE_METHOD = "pymupdf.disclosures.v1"

_TOC_RE = re.compile(r"\btable of contents\b", re.IGNORECASE)
_MDA_START = re.compile(
    r"(?im)^\s*(?:item\s+7\.?\s+management[’']?s discussion|management[’']?s discussion and analysis)"
)
_LEGAL_REG_START = re.compile(
    r"(?im)^\s*(?:item\s+3\.?\s+legal proceedings|item\s+1c\.?\s+cybersecurity|"
    r"item\s+1a\.?\s+risk factors|legal proceedings\b|regulatory (?:matters|capital|compliance|proceedings)\b)"
)
_ITEM8_START = re.compile(
    r"(?im)^\s*(?:item\s+8\.?\s+financial statements|consolidated financial statements\b)"
)
_NOTES_END = re.compile(
    r"(?im)^\s*(?:item\s+9[A-Za-z]?\.|part\s+(?:iii|iv)\b|signatures\b|exhibit\s+\d)"
)
_SECTION_ID_RE = re.compile(
    r"\b(?:Item\s+\d+[A-Za-z]?|Note\s+\d+(?:\.\d+)?|Rule\s+\d+[a-z0-9-]*|"
    r"Section\s+\d+(?:\([a-z0-9]+\))*|ASC\s+\d{3}(?:-\d+)?|Regulation\s+S-[KX]|Basel\s+III)\b",
    re.IGNORECASE,
)
_LEGAL_QUALIFIER_RE = re.compile(
    r"\b(?:except(?:\s+(?:for|as|to\s+the\s+extent))?|subject\s+to|unless|provided\s+that|"
    r"excluding|without\s+admitting|no\s+assurance|may\s+not|could\s+result)\b",
    re.IGNORECASE,
)
_RESTATEMENT_TEXT_RE = re.compile(
    r"\b(?:restated|restatement|as\s+previously\s+reported|originally\s+reported|"
    r"reclassified|reclassification|revision\s+of\s+prior)\b",
    re.IGNORECASE,
)
_NOTES_SECTION = re.compile(
    r"(?im)^\s*(?:\d+\.\s+)?notes to (?:the\s+(?:[A-Z][A-Za-z0-9&.,'-]+\s+){0,4})?(?:consolidated )?financial statements\b"
)

_NOTE_WORD_HEADING = re.compile(
    r"^(?:Note|NOTE)\s+(?P<num>[1-9]\d?(?:\.\d{1,2}){0,2})(?:\s*[–—:\-.]\s+|\s+)(?P<title>[A-Z][A-Z0-9 ,&/’'()–—-]{2,95})$"
    r"|^(?:Note|NOTE)\s+(?P<num2>[1-9]\d?(?:\.\d{1,2}){0,2})\s*[–—:\-.]\s+(?P<title2>.+)$"
)
_NOTE_DECIMAL_HEADING = re.compile(
    r"^(?P<num>\d+\.\d+(?:\.\d+)?)\s+(?P<title>[A-Z][^\n]{2,90})$"
)
_NOTE_INT_HEADING = re.compile(
    r"^(?P<num>[1-9]\d?)\.\s+(?P<title>[A-Z][A-Za-z0-9 ,&/’'()-]{2,85})$"
)
_STOP_TITLE_PHRASES = (
    " for further",
    " for more information",
    " see ",
    " refer to",
    " included in",
    " are as follows",
)

_SCALE_RE = re.compile(
    r"\((?:dollars?\s+|euros?\s+|pounds?\s+)?(?:in\s+)?(thousands?|millions?|billions?|crore|lakhs?)\b|"
    r"\b(?:in\s+|(?:₹|inr|\$|usd|€|eur|£|gbp)\s*)(thousands?|millions?|billions?|crore)\b",
    re.IGNORECASE,
)
_SCALE_MAP = {
    "thousand": 1000,
    "thousands": 1000,
    "million": 1000000,
    "millions": 1000000,
    "crore": 10000000,
    "billion": 1000000000,
    "billions": 1000000000,
}

_METRIC_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\biphone\b"), "iphone_revenue"),
    (re.compile(r"\bmac\b"), "mac_revenue"),
    (re.compile(r"\bipad\b"), "ipad_revenue"),
    (re.compile(r"\bwearables\b"), "wearables_revenue"),
    (re.compile(r"\bservices\b"), "services_revenue"),
    (re.compile(r"\braw materials\b"), "raw_materials_inventory"),
    (
        re.compile(r"\bgoods in process\b|\bwork in process\b"),
        "goods_in_process_inventory",
    ),
    (re.compile(r"\bfinished goods\b"), "finished_goods_inventory"),
    (re.compile(r"\bdeferred tax assets\b"), "deferred_tax_assets"),
    (re.compile(r"\bincome taxes payable\b"), "income_taxes_payable"),
    (re.compile(r"\btotal term debt principal\b"), "term_debt_principal"),
    (re.compile(r"\btotal term debt\b"), "total_term_debt"),
    (re.compile(r"\bcet1\b|\bcommon equity tier\s*1\b"), "common_equity_tier_1_ratio"),
    (re.compile(r"\blegal\s+(?:accrual|reserve|settlement|loss)\b"), "legal_accruals"),
    (re.compile(r"\bin current and deposit accounts\b"), "bank_cash_balances"),
    (re.compile(r"\bu\.?s\.?\s*federal\b"), "current_taxes_federal"),
    (re.compile(r"\bu\.?s\.?\s*state and local\b"), "current_taxes_state"),
    (re.compile(r"^foreign$"), "foreign_component"),
    (re.compile(r"^domestic$|^u\.?s\.?$"), "domestic_component"),
]


def _printed_page(text: str) -> int | None:
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    for line in reversed(lines[-4:]):
        m = re.search(r"(?:^|\||\bpage\s+)\s*(\d{1,4})\s*$", line, re.IGNORECASE)
        if m:
            return int(m[1])
    for line in lines[:4]:
        if re.fullmatch(r"\d{1,4}", line):
            return int(line)
    return None


def _parse_note_heading(line: str, in_notes: bool) -> tuple[str, str] | None:
    s = " ".join(line.split())
    if len(s) < 5 or len(s) > 120:
        return None
    low = s.lower()
    if any(p in low for p in _STOP_TITLE_PHRASES):
        return None
    if m := _NOTE_WORD_HEADING.match(s):
        num = m.group("num") or m.group("num2")
        title = (m.group("title") or m.group("title2") or "").strip()
        if title.endswith(".") and "inc." not in low and "etc." not in low:
            return None
        return num, s
    if in_notes:
        if m := _NOTE_DECIMAL_HEADING.match(s):
            return m.group("num"), s
        if m := _NOTE_INT_HEADING.match(s):
            title = m.group("title").strip()
            if not title.endswith(".") and not re.match(r"^(?:19|20)\d\d\b", s):
                return m.group("num"), s
    return None


def _segment_pages(pages: list[str], statement_pages: set[int]) -> dict[int, str]:
    """Classify pages into mda, financial_statements, notes, accounting_policies, or skip."""
    sections: dict[int, str] = {}
    small_doc = len(pages) <= 25
    cur = "front"
    notes_seen = False
    for idx, text in enumerate(pages):
        head = text[:1200]
        if idx < 6 and _TOC_RE.search(head):
            sections[idx] = "skip"
            continue
        if notes_seen and _NOTES_END.search(head):
            cur = "back"
        elif idx in statement_pages:
            sections[idx] = "financial_statements"
            cur = "financial_statements"
            continue
        elif _LEGAL_REG_START.search(head):
            cur = "legal_regulatory"
        elif _MDA_START.search(head) and idx > 3:
            cur = "mda"
        elif (
            _NOTES_SECTION.search(head)
            or cur == "financial_statements"
            and re.search(r"(?im)^\s*1\.\s+overview\b", head)
        ):
            cur = "notes"
            notes_seen = True
        elif (
            _ITEM8_START.search(head) and idx > 5 and cur in {"mda", "legal_regulatory"}
        ):
            cur = "financial_statements"
        elif (
            cur == "financial_statements"
            and _parse_note_heading(
                next((l for l in text.splitlines() if l.strip()), ""), True
            )
            or _NOTE_WORD_HEADING.match(" ".join(text.splitlines()[:3]))
        ):
            cur = "notes"
            notes_seen = True
        elif small_doc:
            if re.search(r"(?im)^\s*(?:note\s+\d|notes to)", text):
                cur = "notes"
                notes_seen = True
            elif re.search(
                r"(?im)\b(?:item\s+3|legal proceedings|regulatory (?:capital|compliance|matters))\b",
                text,
            ):
                cur = "legal_regulatory"
            elif re.search(r"(?im)\bmanagement[’']?s discussion\b|\bmd&a\b", text):
                cur = "mda"
        # Scan any heading inside top 12 lines in case statements ended mid-page
        if cur == "financial_statements":
            for raw in text.splitlines()[:20]:
                if re.match(r"^(?:Note|NOTE)\s+\d", " ".join(raw.split())):
                    cur = "notes"
                    notes_seen = True
                    break
        sections[idx] = cur
    return sections


def _detect_scale_currency(
    caption: str, default_currency: str, default_scale: int
) -> tuple[str, int]:
    curr = default_currency
    # Prefer explicit reporting-currency symbols/declarations over incidental
    # debt-instrument labels (e.g., "1.13% EUR note due 2023" in a USD filing).
    explicit_patterns: list[tuple[str, str]] = [
        (
            "INR",
            r"₹|\bin\s+(?:inr|rupees?)\b|\b(?:inr|rupees?)\s+(?:in\s+)?(?:thousands?|millions?|billions?|crore|lakhs?)\b",
        ),
        (
            "EUR",
            r"€|\bin\s+(?:eur|euros?)\b|\b(?:eur|euros?)\s+(?:in\s+)?(?:thousands?|millions?|billions?)\b",
        ),
        (
            "GBP",
            r"£|\bin\s+(?:gbp|pounds?|sterling)\b|\b(?:gbp|pounds?)\s+(?:in\s+)?(?:thousands?|millions?|billions?)\b",
        ),
        (
            "USD",
            r"\$|\bin\s+(?:usd|u\.?s\.?\s+dollars?|dollars?)\b|\b(?:usd|dollars?)\s+(?:in\s+)?(?:thousands?|millions?|billions?)\b",
        ),
    ]
    declared = [
        code
        for code, pat in explicit_patterns
        if re.search(pat, caption, re.IGNORECASE)
    ]
    if default_currency in declared:
        curr = default_currency
    elif declared:
        curr = declared[0]
    scale = default_scale
    if m := _SCALE_RE.search(caption):
        word = (m.group(1) or m.group(2) or "").lower()
        scale = _SCALE_MAP.get(word, scale)
    elif curr == "INR" and re.search(r"\bcrore\b", caption, re.IGNORECASE):
        scale = 10000000
    return curr, scale


def _group_bands(words: list[tuple]) -> list[list[tuple]]:
    bands: list[list[tuple]] = []
    for w in sorted(words, key=lambda x: (x[1], x[0])):
        if not bands or abs(w[1] - bands[-1][0][1]) > 3.5:
            bands.append([])
        bands[-1].append(w)
    for b in bands:
        b.sort(key=lambda x: x[0])
    return bands


def _band_text(band: list[tuple]) -> str:
    return " ".join(w[4] for w in band)


def _metric_key_for_row(
    label: str, sub_title: str | None, context: str | None
) -> str | None:
    clean = re.sub(r"[^a-z0-9. ]+", " ", label.lower()).strip()
    sub = (sub_title or "").lower()
    ctx = (context or "").lower()
    for pat, key in _METRIC_RULES:
        if pat.search(clean):
            if key in {"foreign_component", "domestic_component"}:
                if "deferred tax" in sub:
                    return "deferred_taxes_" + key.split("_")[0]
                if "current tax" in sub:
                    return "current_taxes_" + key.split("_")[0]
                if "income before income taxes" in ctx:
                    return "pretax_income_" + key.split("_")[0]
            return key
    slug = re.sub(r"\s+", "_", re.sub(r"[^a-z0-9 ]+", " ", clean).strip())
    return slug[:60] if slug and len(slug) >= 3 else None


def _exact_word_box(page, word: tuple, raw: str) -> list[float]:
    box = [round(word[0], 2), round(word[1], 2), round(word[2], 2), round(word[3], 2)]
    # Verify PyMuPDF clip matches exact single token; shrink by 0.05pt if overlapping neighbors.
    clipped = page.get_text("words", clip=pymupdf.Rect(box), sort=True)
    if len(clipped) == 1 and clipped[0][4] == raw:
        return box
    shrunk = [
        round(word[0] + 0.05, 2),
        round(word[1] + 0.05, 2),
        round(word[2] - 0.05, 2),
        round(word[3] - 0.05, 2),
    ]
    clipped2 = page.get_text("words", clip=pymupdf.Rect(shrunk), sort=True)
    if len(clipped2) == 1 and clipped2[0][4] == raw:
        return shrunk
    return box


def _is_maturity_year(token: str) -> bool:
    return bool(re.fullmatch(r"20\d\d", token))


def _make_item_id(doc_id: str, *parts: object) -> str:
    identity = "/".join(str(p) for p in (doc_id, *parts))
    return "d_" + str(uuid5(NAMESPACE_URL, identity))


def _col_superheader(
    bands: list[list[tuple]], b_idx: int, cx: float, tol: float = 55.0
) -> tuple[str | None, str | None]:
    """Read merged/multi-level column superheader words directly above column center cx."""
    base_y = bands[b_idx][0][1]
    parts: list[str] = []
    for back in range(1, 3):
        if b_idx - back < 0:
            break
        up = bands[b_idx - back]
        if base_y - up[0][1] > 34:
            break
        hits = [w[4] for w in up if abs((w[0] + w[2]) / 2 - cx) <= tol]
        if hits:
            parts.insert(0, " ".join(hits))
    super_txt = " ".join(parts).strip() or None
    low = (super_txt or "").lower()
    rstat: str | None = None
    if re.search(
        r"\b(?:as\s+previously\s+reported|previously\s+reported|as\s+originally\s+reported|original)\b",
        low,
    ):
        rstat = "original"
    elif re.search(r"\b(?:adjustments?|reclassif(?:ications?)?)\b", low):
        rstat = "adjustment"
    elif re.search(r"\b(?:as\s+)?(?:restated|revised)\b", low):
        rstat = "restated"
    return super_txt, rstat


def _extract_note_tables(
    page,
    doc: Document,
    idx: int,
    printed: int | None,
    section: str,
    note_for_y,
    subsection_by_y: list[tuple[float, str]],
    default_currency: str,
    default_scale: int,
    default_scope: str,
    prev_table_state: dict | None = None,
) -> tuple[list[DisclosureItem], dict | None]:
    words = page.get_text("words", sort=True)
    if not words:
        return [], None
    bands = _group_bands(words)
    items: list[DisclosureItem] = []

    def sub_for_y(y: float) -> str | None:
        picked = None
        for sy, stitle in subsection_by_y:
            if sy <= y:
                picked = stitle
        return picked

    def nearby_caption(y: float, hint: str) -> str:
        lines = [_band_text(b) for b in bands if y - 140 <= b[0][1] <= y + 32]
        local = " ".join(" ".join(lines).split())[-280:]
        if not _SCALE_RE.search(local) and hint:
            hint_curr, hint_scale = _detect_scale_currency(
                hint, default_currency, default_scale
            )
            scale_word = {
                1000: "thousands",
                1000000: "millions",
                1000000000: "billions",
                10000000: "crore",
            }.get(hint_scale)
            prefix = f"({hint_curr}, in {scale_word})" if scale_word else hint[:80]
            return f"{prefix} {local}".strip()[-320:]
        return local[-320:]

    # 1. Detect multi-year and multi-level column headers
    header_indices: list[
        tuple[int, list[tuple[float, str, bool, str | None, str | None]]]
    ] = []
    for b_idx, band in enumerate(bands):
        txt = _band_text(band)
        year_words = [
            w for w in band if re.fullmatch(r"(?:FY)?20\d\d", w[4], re.IGNORECASE)
        ]
        # Handle Indian Note style where header line has "As at March 31," then next band has "2025" / "2024"
        if (
            len(year_words) == 1
            and b_idx + 1 < len(bands)
            and re.search(r"\b(?:as at|year ended|march 31)\b", txt, re.IGNORECASE)
        ):
            nxt_years = [
                w
                for w in bands[b_idx + 1]
                if re.fullmatch(r"(?:FY)?20\d\d", w[4], re.IGNORECASE)
            ]
            if len(nxt_years) == 1 and abs(bands[b_idx + 1][0][1] - band[0][1]) <= 14:
                year_words = sorted([year_words[0], nxt_years[0]], key=lambda w: w[0])
        # Exclude prose sentences containing years or date ranges
        if any(w[4].endswith("%") or w[4] in {"$", "₹"} for w in band) or re.search(
            r"20\d\d\s*[–—-]\s*20\d\d", txt
        ):
            continue
        if (
            len(year_words) == 1
            and len(band) <= 4
            and re.fullmatch(
                r"(?:(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2},?\s+)?(?:fy\s*)?20\d\d",
                txt.strip(),
                re.IGNORECASE,
            )
        ):
            yw = year_words[0]
            yr = yw[4][-4:]
            y_cx = (yw[0] + yw[2]) / 2
            matched_cons = False
            for off in range(1, 5):
                if b_idx + off < len(bands) and re.search(
                    r"\bconsolidated\b",
                    _band_text(bands[b_idx + off]),
                    re.IGNORECASE,
                ):
                    cons_words = [
                        w
                        for w in bands[b_idx + off]
                        if re.fullmatch(r"consolidated", w[4], re.IGNORECASE)
                    ]
                    if cons_words:
                        cw = cons_words[0]
                        c_cx = (cw[0] + cw[2]) / 2
                        header_indices.append(
                            (
                                b_idx + off,
                                [(c_cx, f"FY{yr}", False, "Consolidated", None)],
                            )
                        )
                        matched_cons = True
                        break
            if matched_cons:
                continue
            if len(band) == 1 and b_idx + 1 < len(bands):
                nxt_b = bands[b_idx + 1]
                if any(
                    parse_value(w[4]) is not None
                    and abs((w[0] + w[2]) / 2 - y_cx) <= page.rect.width / 8
                    for w in nxt_b
                ) and any(
                    (w[0] + w[2]) / 2 < y_cx - 20 and re.search(r"[A-Za-z]", w[4])
                    for w in nxt_b
                ):
                    header_indices.append(
                        (b_idx, [(y_cx, f"FY{yr}", False, None, None)])
                    )
                    continue
        if len(year_words) < 2 or len(band) > 14:
            continue
        if (
            re.search(
                r"\b(?:compared|respectively|and|for the|as of)\b", txt, re.IGNORECASE
            )
            and len(band) > 6
            and not re.search(
                r"\b(?:year ended|years ended|as at|commencing in|restated|previously reported)\b",
                txt,
                re.IGNORECASE,
            )
        ):
            continue
        _n_num, n_title, _ = note_for_y(band[0][1], band[0][0])
        cap_hdr = " ".join(_band_text(b) for b in bands[max(0, b_idx - 3) : b_idx + 1])
        year_counts: dict[str, int] = defaultdict(int)
        for w in year_words:
            year_counts[w[4][-4:]] += 1
        cols: list[tuple[float, str, bool, str | None, str | None]] = []
        seen_cols: set[tuple[str, str | None, str | None]] = set()
        for w in sorted(year_words, key=lambda x: x[0]):
            yr = w[4][-4:]
            cx = (w[0] + w[2]) / 2
            super_hdr, rstat = _col_superheader(bands, b_idx, cx)
            if year_counts[yr] > 1 and not (rstat or super_hdr):
                continue
            col_key = (yr, rstat, super_hdr if year_counts[yr] > 1 else None)
            if col_key in seen_cols:
                continue
            seen_cols.add(col_key)
            is_future = bool(
                (
                    (
                        n_title
                        and ("debt" in n_title.lower() or "borrow" in n_title.lower())
                    )
                    or re.search(r"\bmaturit(?:y|ies)\b", cap_hdr, re.IGNORECASE)
                )
                and yr >= "2025"
                and len(year_words) >= 4
                and rstat is None
            )
            period_label = yr if is_future else f"FY{yr}"
            cols.append((cx, period_label, is_future, super_hdr, rstat))
        for w in band:
            if re.fullmatch(r"thereafter|after", w[4], re.IGNORECASE):
                cols.append(((w[0] + w[2]) / 2, "Thereafter", True, None, None))
        if len(cols) >= 2:
            cols.sort(key=lambda c: c[0])
            if b_idx + 1 < len(bands):
                amt_words = [w for w in bands[b_idx + 1] if w[4].lower() == "amount"]
                if len(amt_words) == len(cols):
                    cols = [
                        ((aw[0] + aw[2]) / 2, c[1], c[2], c[3], c[4])
                        for aw, c in zip(
                            sorted(amt_words, key=lambda w: w[0]), cols, strict=True
                        )
                    ]
            header_indices.append((b_idx, cols))

    used_word_keys: set[tuple[float, float, str]] = set()
    last_table_state: dict | None = None

    def _emit_table_rows(
        row_start: int,
        row_end: int,
        cols: list[tuple[float, str, bool, str | None, str | None]],
        table_id: str,
        note_number: str | None,
        note_title: str | None,
        cap: str,
        curr: str,
        tbl_scale: int,
        sub_title: str | None,
        *,
        continued_from_page: int | None = None,
    ) -> int:
        centers = [c[0] for c in cols]
        if len(cols) == 1 and cols[0][3] == "Consolidated":
            radius = min(55.0, page.rect.width / 10)
        else:
            radius = 0.48 * min(
                (b - a for a, b in itertools.pairwise(centers)),
                default=page.rect.width / 8,
            )
        first_col_left = min(centers) - radius
        row_count = 0
        cur_sub = sub_title
        row_ctx = cap + " " + (cur_sub or "")
        row_stack: list[tuple[float, str]] = []
        for row_bi in range(row_start, row_end):
            band = bands[row_bi]
            txt_band = _band_text(band).strip()
            if txt_band.lower() in {"current taxes", "deferred taxes"}:
                cur_sub = txt_band
                row_ctx = cap + " " + txt_band
                row_stack.clear()
                continue
            if (
                len(band) > 16
                and sum(1 for w in band if parse_value(w[4]) is not None) == 0
            ):
                break
            label_words = [
                w
                for w in band
                if (w[0] + w[2]) / 2 < first_col_left and w[4] not in {"$", "₹", "USD"}
            ]
            label = " ".join(w[4] for w in label_words).strip()
            has_nums = any(
                (w[0] + w[2]) / 2 >= first_col_left and parse_value(w[4]) is not None
                for w in band
            )
            if label and not has_nums:
                lx = label_words[0][0] if label_words else 0.0
                while row_stack and row_stack[-1][0] >= lx - 3.0:
                    row_stack.pop()
                row_stack.append((lx, label.rstrip(":")))
                continue
            is_horiz_maturity = not label and all(c[2] for c in cols)
            if is_horiz_maturity:
                label = "Maturity principal"
            if not label:
                continue
            lx = label_words[0][0] if label_words else 0.0
            active_parents = [
                nm for px, nm in row_stack if px < lx - 3.0 or nm != label
            ]
            row_path = " > ".join([*active_parents, label]) if active_parents else label
            parent_row = active_parents[-1] if active_parents else None
            row_count += 1
            for w in band:
                cx = (w[0] + w[2]) / 2
                if cx < first_col_left:
                    continue
                if w[4].strip() in DASHES:
                    continue
                raw_clean = w[4].strip()
                is_pct = raw_clean.endswith("%")
                val = parse_value(raw_clean)
                if val is None:
                    continue
                matched = [c for c in cols if abs(c[0] - cx) <= radius]
                if len(matched) != 1:
                    continue
                _, period_col, is_maturity, super_hdr, rstat = matched[0]
                key_tok = (round(w[0], 1), round(w[1], 1), w[4])
                if key_tok in used_word_keys:
                    continue
                used_word_keys.add(key_tok)
                box = _exact_word_box(page, w, w[4])
                unit = "%" if is_pct else curr
                cell_scale = 1 if is_pct else tbl_scale
                mkey = (
                    f"debt_maturity_{period_col.lower()}"
                    if is_maturity
                    else _metric_key_for_row(label, cur_sub, row_ctx)
                )
                col_tag = (
                    f"{period_col} ({rstat})"
                    if rstat
                    else (
                        f"{period_col} ({super_hdr})"
                        if super_hdr and continued_from_page is None and rstat
                        else period_col
                    )
                )
                id_parts: tuple[object, ...] = (
                    (table_id, idx, row_count, col_tag, raw_clean)
                    if continued_from_page is not None
                    else (
                        (table_id, row_count, col_tag, raw_clean)
                        if rstat
                        else (table_id, row_count, period_col, raw_clean)
                    )
                )
                did = _make_item_id(doc.document_id, *id_parts)
                quals: dict = {
                    "caption": cap[-320:],
                    "is_maturity": is_maturity,
                }
                if row_path != label:
                    quals["row_path"] = row_path
                    quals["parent_row"] = parent_row
                if super_hdr:
                    quals["column_superheader"] = super_hdr
                if rstat:
                    quals["restatement_status"] = rstat
                if continued_from_page is not None:
                    quals["continued_from_page"] = continued_from_page
                items.append(
                    DisclosureItem(
                        disclosure_id=did,
                        document_id=doc.document_id,
                        evidence_type="footnote_table_cell",
                        source_section=section,
                        note_number=note_number,
                        note_title=note_title,
                        subsection_title=cur_sub,
                        table_id=table_id,
                        row_label=label,
                        col_label=col_tag if rstat else period_col,
                        metric_key=mkey,
                        text=w[4],
                        numeric_value=val,
                        unit=unit,
                        currency=None if is_pct else curr,
                        scale=cell_scale,
                        period=period_col,
                        scope=default_scope,
                        qualifiers=quals,
                        pdf_page_index=idx,
                        printed_page_number=printed,
                        bbox=box,
                        extraction_method=DISCLOSURE_METHOD,
                        extraction_confidence=0.95,
                    )
                )
        return row_count

    # 1b. Handle multi-page continuation rows before the first header on this page
    if prev_table_state is not None:
        first_hdr = header_indices[0][0] if header_indices else len(bands)
        top_n_num, _, _ = note_for_y(bands[0][0][1], bands[0][0][0])
        if (
            prev_table_state["note_number"]
            and top_n_num == prev_table_state["note_number"]
        ):
            cont_cols = prev_table_state["cols"]
            centers = [c[0] for c in cont_cols]
            radius = 0.48 * min(
                (b - a for a, b in itertools.pairwise(centers)),
                default=page.rect.width / 8,
            )
            first_left = min(centers) - radius
            aligned_hits = 0
            for b in bands[:first_hdr]:
                if any(
                    (w[0] + w[2]) / 2 >= first_left and parse_value(w[4]) is not None
                    for w in b
                ):
                    aligned_hits += 1
            if aligned_hits >= 1:
                rc = _emit_table_rows(
                    0,
                    first_hdr,
                    cont_cols,
                    prev_table_state["table_id"],
                    prev_table_state["note_number"],
                    prev_table_state["note_title"],
                    prev_table_state["caption"],
                    prev_table_state["currency"],
                    prev_table_state["scale"],
                    prev_table_state["sub_title"],
                    continued_from_page=prev_table_state["page"],
                )
                if rc > 0 and not header_indices:
                    last_table_state = {**prev_table_state}

    for h_idx, (band_i, cols) in enumerate(header_indices):
        next_band_limit = (
            header_indices[h_idx + 1][0]
            if h_idx + 1 < len(header_indices)
            else len(bands)
        )
        y_header = bands[band_i][0][1]
        note_number, note_title, caption_hint = note_for_y(
            y_header, bands[band_i][0][0]
        )
        cap = nearby_caption(y_header, caption_hint)
        curr, tbl_scale = _detect_scale_currency(cap, default_currency, default_scale)
        sub_title = sub_for_y(y_header)
        table_id = f"note:{note_number or section}:{idx}:{h_idx}"
        rc = _emit_table_rows(
            band_i + 1,
            next_band_limit,
            cols,
            table_id,
            note_number,
            note_title,
            cap,
            curr,
            tbl_scale,
            sub_title,
        )
        if (
            rc > 0
            and h_idx == len(header_indices) - 1
            and next_band_limit == len(bands)
        ):
            last_table_state = {
                "cols": cols,
                "table_id": table_id,
                "note_number": note_number,
                "note_title": note_title,
                "caption": cap,
                "currency": curr,
                "scale": tbl_scale,
                "sub_title": sub_title,
                "page": idx,
            }

    # 2. Extract 2-column vertical maturity schedules (e.g. Apple Note 10: "2027 $ 9,991")
    mat_bands = [
        (bi, b)
        for bi, b in enumerate(bands)
        if len(b) <= 5
        and (_is_maturity_year(b[0][4]) or b[0][4].lower() == "thereafter")
        and any(
            parse_value(w[4]) is not None
            and (round(w[0], 1), round(w[1], 1), w[4]) not in used_word_keys
            for w in b[1:]
        )
    ]
    if len(mat_bands) >= 3:
        y_mat = mat_bands[0][1][0][1]
        note_number, note_title, caption_hint = note_for_y(y_mat, mat_bands[0][1][0][0])
        cap = nearby_caption(y_mat, caption_hint)
        curr, tbl_scale = _detect_scale_currency(cap, default_currency, default_scale)
        table_id = f"note:{note_number or section}:{idx}:mat"
        sub_title = sub_for_y(y_mat) or "Maturity Schedule"
        if re.search(r"\blease\b", (note_title or "") + " " + cap, re.IGNORECASE):
            prefix_key = "lease_maturity_"
        elif re.search(
            r"\bintangib|amortiz", (note_title or "") + " " + cap, re.IGNORECASE
        ):
            prefix_key = "amortization_"
        elif re.search(
            r"\bpurchase obligations?\b|\bcommitments\b",
            (note_title or "") + " " + cap,
            re.IGNORECASE,
        ):
            prefix_key = "purchase_obligation_"
        else:
            prefix_key = "debt_maturity_"
        for r_idx, (_, band) in enumerate(mat_bands):
            yr = band[0][4]
            num_words = [w for w in band[1:] if parse_value(w[4]) is not None]
            if not num_words or len(num_words) > 1:
                continue
            w = num_words[0]
            val = parse_value(w[4])
            if val is None:
                continue
            box = _exact_word_box(page, w, w[4])
            mkey = prefix_key + yr.lower()
            did = _make_item_id(doc.document_id, table_id, r_idx, yr, w[4])
            items.append(
                DisclosureItem(
                    disclosure_id=did,
                    document_id=doc.document_id,
                    evidence_type="footnote_table_cell",
                    source_section=section,
                    note_number=note_number,
                    note_title=note_title,
                    subsection_title=sub_title,
                    table_id=table_id,
                    row_label=yr,
                    col_label="Amount",
                    metric_key=mkey,
                    text=w[4],
                    numeric_value=val,
                    unit=curr,
                    currency=curr,
                    scale=tbl_scale,
                    period=yr,
                    scope=default_scope,
                    qualifiers={
                        "caption": cap[-320:],
                        "is_maturity": True,
                    },
                    pdf_page_index=idx,
                    printed_page_number=printed,
                    bbox=box,
                    extraction_method=DISCLOSURE_METHOD,
                    extraction_confidence=0.95,
                )
            )

    return items, last_table_state


_NARRATIVE_RESPECTIVELY_RE = re.compile(
    r"\b(?:As of|At)\s+(?:[A-Za-z]+\s+\d{1,2},\s*)?(20\d\d)\s+and\s+(20\d\d),\s+"
    r"(?:we|the\s+Company)\s+had\s+"
    r"([$€£₹])([\d,]+(?:\.\d+)?)\s*(million|billion|thousand)?\s+and\s+"
    r"(?:[$€£₹])?([\d,]+(?:\.\d+)?)\s*(million|billion|thousand)?,\s*respectively,\s+"
    r"in\s+(?:outstanding\s+)?([A-Za-z][A-Za-z0-9 ,/&()-]{2,70}?)(?:\.|,|;|$)",
    re.IGNORECASE,
)


def _extract_narrative_facts(
    page,
    doc: Document,
    idx: int,
    printed: int | None,
    section: str,
    narr_items: list[DisclosureItem],
    default_currency: str,
    default_scope: str,
) -> list[DisclosureItem]:
    """Extract grounded numeric facts from explicit 'respectively' narrative sentences."""
    words = page.get_text("words", sort=True)
    if not words:
        return []
    scale_map = {"thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}
    curr_map = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR"}
    out: list[DisclosureItem] = []
    seen_ids: set[str] = set()
    for ni in narr_items:
        if ni.pdf_page_index != idx or not ni.note_number:
            continue
        for m in _NARRATIVE_RESPECTIVELY_RE.finditer(ni.text):
            y1, y2 = m.group(1), m.group(2)
            curr = curr_map.get(m.group(3), default_currency)
            v1_raw, u1 = m.group(4), (m.group(5) or "").lower()
            v2_raw, u2 = m.group(6), (m.group(7) or u1).lower()
            label = " ".join(m.group(8).split()).strip()
            if not label:
                continue
            for yr, v_raw, u_word in ((y1, v1_raw, u1), (y2, v2_raw, u2)):
                val = parse_value(v_raw)
                if val is None:
                    continue
                sc = scale_map.get(u_word, 1)
                target_norm = v_raw.replace(",", "")
                cand_words = [
                    w
                    for w in words
                    if w[4].lstrip("$€£₹").replace(",", "") == target_norm
                ]
                if not cand_words:
                    continue
                if ni.bbox and len(ni.bbox) == 4:
                    w = min(
                        cand_words,
                        key=lambda cw: abs(
                            ((cw[1] + cw[3]) / 2) - ((ni.bbox[1] + ni.bbox[3]) / 2)
                        ),
                    )
                else:
                    w = cand_words[0]
                box = _exact_word_box(page, w, w[4])
                did = _make_item_id(
                    doc.document_id, "narr_fact", idx, ni.note_number, yr, label, w[4]
                )
                if did in seen_ids:
                    continue
                seen_ids.add(did)
                out.append(
                    DisclosureItem(
                        disclosure_id=did,
                        document_id=doc.document_id,
                        evidence_type="footnote_table_cell",
                        source_section=section,
                        note_number=ni.note_number,
                        note_title=ni.note_title,
                        subsection_title=ni.subsection_title,
                        table_id=f"note:{ni.note_number}:{idx}:narr",
                        row_label=label,
                        col_label=f"FY{yr}",
                        metric_key=_metric_key_for_row(
                            label, ni.subsection_title, ni.text[:160]
                        ),
                        text=w[4],
                        numeric_value=val,
                        unit=curr,
                        currency=curr,
                        scale=sc,
                        period=f"FY{yr}",
                        scope=default_scope,
                        qualifiers={
                            "caption": m.group(0)[:240],
                            "narrative_fact": True,
                        },
                        pdf_page_index=idx,
                        printed_page_number=printed,
                        bbox=box,
                        extraction_method="pymupdf.disclosures.narrative.v1",
                        extraction_confidence=0.92,
                    )
                )
    return out


def _extract_narratives(
    page,
    doc: Document,
    idx: int,
    printed: int | None,
    section: str,
    note_for_y,
    default_currency: str,
    default_scope: str,
) -> tuple[list[DisclosureItem], list[tuple[float, str]]]:
    blocks = page.get_text("blocks", sort=True)
    items: list[DisclosureItem] = []
    subsections: list[tuple[float, str]] = []
    cur_sub: str | None = None

    for b_idx, blk in enumerate(blocks):
        x0, y0, x1, y1, raw = blk[0], blk[1], blk[2], blk[3], blk[4]
        text = " ".join(raw.split())
        if not text:
            continue
        # Footer / page marker skip
        if y0 > page.rect.height * 0.88 and len(text) < 70:
            continue
        if (
            len(text) < 85
            and not text.endswith(".")
            and re.match(r"^[A-Z][A-Za-z0-9 ,&/’'()-]{2,80}$", text)
            and not _parse_note_heading(text, True)
            and not _NOTES_SECTION.match(text)
        ):
            cur_sub = text
            subsections.append((y0, text))
            continue
        # Keep genuine prose blocks (avoid purely tabular number dumps)
        if len(text) < 55:
            continue
        alpha_chars = sum(c.isalpha() for c in text)
        digit_chars = sum(c.isdigit() for c in text)
        if alpha_chars < 35 or digit_chars > alpha_chars * 0.45:
            continue
        # Reject financial statement / note table rows masquerading as short prose blocks
        toks = text.split()
        num_toks = sum(
            1
            for t in toks
            if t in DASHES or parse_value(t) is not None or re.fullmatch(r"[$₹%]+", t)
        )
        if (
            not text.endswith(".")
            and re.search(r"(?:—|–|\([\d,]+\)|\d[\d,.]*)\s*$", text)
            and num_toks >= 2
        ) or (len(toks) > 0 and num_toks / len(toks) > 0.3):
            continue
        note_number, note_title, _ = note_for_y(y0, x0)
        section_ids = sorted(
            {m for m in _SECTION_ID_RE.findall(text)}, key=len, reverse=True
        )[:4]
        legal_quals = sorted({m.lower() for m in _LEGAL_QUALIFIER_RE.findall(text)})[:6]
        is_restate = bool(_RESTATEMENT_TEXT_RE.search(text))
        is_legal = bool(
            section == "legal_regulatory"
            or re.search(
                r"\b(?:legal proceedings|litigation|lawsuit|consent decree|regulatory|"
                r"contingencies|compliance|antitrust|penalty|cet1|tier\s*1|cybersecurity)\b",
                (note_title or "") + " " + (cur_sub or "") + " " + text[:400],
                re.IGNORECASE,
            )
        )
        etype = (
            "mda_narrative"
            if section == "mda"
            else "legal_regulatory_narrative"
            if is_legal
            else "restatement_narrative"
            if is_restate
            else "policy_narrative"
            if note_number == "1" or section == "accounting_policies"
            else "footnote_narrative"
        )
        yrs = re.findall(r"\b(20\d\d)\b", text)
        period = f"FY{max(yrs)}" if yrs else None
        quals: dict | None = None
        if section_ids or legal_quals or is_restate:
            quals = {}
            if section_ids:
                quals["section_id"] = section_ids[0]
                quals["section_ids"] = section_ids
            if legal_quals:
                quals["legal_qualifiers"] = legal_quals
            if is_restate:
                quals["restatement_disclosure"] = True
        did = _make_item_id(doc.document_id, "nar", idx, b_idx, text[:48])
        items.append(
            DisclosureItem(
                disclosure_id=did,
                document_id=doc.document_id,
                evidence_type=etype,
                source_section=section,
                note_number=note_number,
                note_title=note_title,
                subsection_title=cur_sub,
                table_id=None,
                row_label=None,
                col_label=None,
                metric_key=None,
                text=text[:1500],
                numeric_value=None,
                unit=None,
                currency=default_currency,
                scale=None,
                period=period,
                scope=default_scope,
                qualifiers=quals,
                pdf_page_index=idx,
                printed_page_number=printed,
                bbox=[round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                extraction_method=DISCLOSURE_METHOD,
                extraction_confidence=0.9,
            )
        )
    return items, subsections


def link_statement_facts(
    db: Session,
    doc: Document,
    fact_rows: list[Fact],
    disclosure_rows: list[DisclosureItem],
    pages: list[str],
) -> None:
    """Persist structured links between primary statement facts and footnote disclosures."""
    by_note_target: dict[str, list[DisclosureItem]] = {}
    for d in disclosure_rows:
        if (
            d.document_id == doc.document_id
            and d.note_number
            and d.source_section in {"notes", "accounting_policies"}
        ):
            by_note_target.setdefault(d.note_number, []).append(d)

    # Topic candidates are discovery metadata, not evidence for individual cells.
    def note_rep(num: str) -> list[DisclosureItem]:
        cands = by_note_target.get(num, [])
        headings = [c for c in cands if c.evidence_type == "footnote_heading"]
        tables = [c for c in cands if c.evidence_type == "footnote_table_cell"][:2]
        return (headings[:1] + tables)[:3] or cands[:2]

    topic_map: dict[str, tuple[str, ...]] = {
        "revenue": ("revenue", "disaggregated", "net sales"),
        "product_revenue": ("revenue",),
        "service_revenue": ("revenue",),
        "cash": ("cash", "investments", "financial instruments"),
        "current_securities": (
            "investments",
            "financial instruments",
            "marketable securities",
        ),
        "inventory": ("inventor",),
        "ppe": ("property, plant", "property and equipment"),
        "intangible_assets": ("intangible",),
        "current_debt": ("debt", "borrowing"),
        "noncurrent_debt": ("debt", "borrowing"),
        "commercial_paper": ("debt", "borrowing"),
        "total_debt": ("debt", "borrowing"),
        "equity": (
            "shareholders equity",
            "shareholders’ equity",
            "stockholders equity",
            "stockholders’ equity",
            "capital and treasury",
            "capital stock",
        ),
        "other_current_liabilities": ("details", "other current liabilities"),
        "other_noncurrent_assets": ("details", "other assets"),
        "pretax_income": ("income tax",),
        "lease_liabilities": ("lease",),
    }

    seen: set[tuple[str, str, str]] = set()
    for fact in fact_rows:
        if fact.document_id != doc.document_id:
            continue
        if fact.metric_normalized is None and not re.search(
            r"\bnotes?\s+\d", fact.metric_raw, re.IGNORECASE
        ):
            continue
        refs = legacy_links(fact.metric_raw, fact.pdf_page_index, pages)
        for fn in refs:
            num = fn.marker.removeprefix("Note ").strip()
            target = indexed_note_heading(
                fn, by_note_target.get(num, []), doc.document_id
            )
            if target is None:
                continue
            key = (fact.fact_id, target.disclosure_id, "explicit_note_marker")
            if key not in seen:
                seen.add(key)
                db.add(
                    FactDisclosureLink(
                        fact_id=fact.fact_id,
                        disclosure_id=target.disclosure_id,
                        link_type="explicit_note_marker",
                        confidence=0.95,
                    )
                )
        if (
            not any(fn.marker.startswith("Note ") for fn in refs)
            and fact.metric_normalized in topic_map
        ):
            kws = topic_map[fact.metric_normalized]
            matched_notes = [
                note_num
                for note_num, items in by_note_target.items()
                if any(kw in (items[0].note_title or "").lower() for kw in kws)
                and not (
                    fact.metric_normalized == "equity"
                    and re.search(
                        r"\bequity\s+(?:company|affiliate|method)\b",
                        items[0].note_title or "",
                        re.IGNORECASE,
                    )
                )
            ]
            # Only attach section_topic_match when uniquely resolved to a single note
            # so ambiguous multi-note keyword overlaps never create definitive links.
            if len(matched_notes) == 1:
                for target in note_rep(matched_notes[0])[:2]:
                    key = (
                        fact.fact_id,
                        target.disclosure_id,
                        "section_topic_match",
                    )
                    if key not in seen:
                        seen.add(key)
                        db.add(
                            FactDisclosureLink(
                                fact_id=fact.fact_id,
                                disclosure_id=target.disclosure_id,
                                link_type="section_topic_match",
                                confidence=0.8,
                            )
                        )


class FootnoteFactProxy:
    """Fact-compatible view over a verified numeric DisclosureItem for uniform verification."""

    def __init__(
        self,
        item: DisclosureItem,
        company: str,
        reporting_basis: str = "unspecified",
        period_end_date=None,
    ):
        self.fact_id = item.disclosure_id
        self.document_id = item.document_id
        self.company = company
        self.statement = item.source_section
        self.section = item.subsection_title or item.note_title
        self.metric_raw = item.row_label or item.text
        self.metric_normalized = item.metric_key
        self.value = item.numeric_value
        self.raw_text = item.text
        self.scale = item.scale or 1
        self.currency = item.currency
        self.fact_type = "percent" if item.unit == "%" else "monetary"
        self.period = item.period or ""
        self.period_start_date = None
        self.period_end_date = period_end_date
        self.period_type = "annual"
        self.scope = item.scope or "consolidated"
        self.reporting_basis = reporting_basis or "unspecified"
        self.restated = (item.qualifiers or {}).get("restatement_status") == "restated"
        self.pdf_page_index = item.pdf_page_index
        self.printed_page_number = item.printed_page_number
        self.table_id = item.table_id
        self.row = None
        self.col = None
        self.bbox = item.bbox
        self.extraction_method = item.extraction_method
        self.extraction_confidence = item.extraction_confidence
        self.source_kind = "footnote"
        self.source_section = item.source_section
        self.row_label = item.row_label
        self.col_label = item.col_label
        self.note_number = item.note_number
        self.note_title = item.note_title
        self.subsection_title = item.subsection_title
        self.qualifiers = item.qualifiers or {}


def index_disclosures(
    db: Session,
    doc: Document,
    pdf,
    pages: list[str],
    fact_rows: list[Fact],
) -> None:
    """Extract structured footnotes, schedules, narratives, and statement links."""
    statement_pages = {f.pdf_page_index for f in fact_rows}
    page_sections = _segment_pages(pages, statement_pages)
    default_currency = next((f.currency for f in fact_rows if f.currency), "USD")
    default_scale = 10000000 if default_currency == "INR" else 1000000
    default_scope = (
        "consolidated"
        if any(f.scope == "consolidated" for f in fact_rows)
        else (next((f.scope for f in fact_rows if f.scope), None) or "company")
    )

    # Clear existing disclosure items & links safely on re-index
    from .hybrid_retrieval import get_vector_index
    from .models import EvidenceEmbedding

    get_vector_index().remove_document(doc.document_id)
    db.execute(
        delete(EvidenceEmbedding).where(
            EvidenceEmbedding.document_id == doc.document_id
        )
    )
    old_d_ids = list(
        db.scalars(
            select(DisclosureItem.disclosure_id).where(
                DisclosureItem.document_id == doc.document_id
            )
        )
    )
    if old_d_ids:
        db.execute(
            delete(FactDisclosureLink).where(
                FactDisclosureLink.disclosure_id.in_(old_d_ids)
            )
        )
        db.execute(
            delete(DisclosureItem).where(DisclosureItem.document_id == doc.document_id)
        )

    all_items: list[DisclosureItem] = []
    cur_note_num: str | None = None
    cur_note_title: str | None = None
    cur_note_start_page: int | None = None
    cur_note_caption_hint = ""
    prev_table_state: dict | None = None

    for idx, text in enumerate(pages):
        section = page_sections.get(idx, "skip")
        if section not in {"mda", "notes", "accounting_policies", "legal_regulatory"}:
            prev_table_state = None
            continue
        page = pdf[idx]
        printed = _printed_page(text)
        # Update active note heading if found on this page (supports multi-page note continuations).
        blocks = page.get_text("blocks", sort=True)
        in_notes = section in {"notes", "accounting_policies", "legal_regulatory"}
        page_note_markers: list[tuple[float, float, str, str]] = []
        for blk_idx, blk in enumerate(blocks):
            lines = [ln.strip() for ln in blk[4].splitlines() if ln.strip()]
            matched = False
            for ln_idx, line in enumerate(lines):
                parsed_head = _parse_note_heading(line, in_notes)
                if (
                    not parsed_head
                    and in_notes
                    and re.fullmatch(
                        r"(?:NOTE|Note)\s+[1-9]\d?(?:\.\d{1,2}){0,2}[.:]?", line
                    )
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
                        parsed_head = _parse_note_heading(
                            f"{line} {next_line}", in_notes
                        )
                if parsed_head:
                    page_note_markers.append(
                        (blk[1], blk[0], parsed_head[0], parsed_head[1])
                    )
                    matched = True
                    break
            if matched:
                continue

        if page_note_markers:
            # Build (y, x, num, title, hint) spans supporting both stacked and 2-column layouts.
            spans: list[tuple[float, float, str | None, str | None, str]] = [
                (0.0, 0.0, cur_note_num, cur_note_title, cur_note_caption_hint)
            ]
            for y_pos, x_pos, n_num, n_title in sorted(
                page_note_markers, key=lambda item: (item[0], item[1])
            ):
                hint = text[max(0, text.find(n_title)) :][:600]
                spans.append((y_pos, x_pos, n_num, n_title, hint))
                hid = _make_item_id(
                    doc.document_id, "heading", n_num, idx, round(y_pos, 1)
                )
                hbox = [
                    0.0,
                    round(y_pos, 2),
                    round(page.rect.width, 2),
                    round(y_pos + 16, 2),
                ]
                for blk in blocks:
                    if abs(blk[1] - y_pos) < 2.0 and abs(blk[0] - x_pos) < 2.0:
                        hbox = [
                            round(blk[0], 2),
                            round(blk[1], 2),
                            round(blk[2], 2),
                            round(blk[3], 2),
                        ]
                        break
                all_items.append(
                    DisclosureItem(
                        disclosure_id=hid,
                        document_id=doc.document_id,
                        evidence_type="footnote_heading",
                        source_section="accounting_policies"
                        if n_num == "1"
                        else "notes",
                        note_number=n_num,
                        note_title=n_title,
                        subsection_title=None,
                        table_id=None,
                        row_label=None,
                        col_label=None,
                        metric_key=normalize(n_title).replace(" ", "_")[:60],
                        text=n_title,
                        numeric_value=None,
                        unit=None,
                        currency=default_currency,
                        scale=None,
                        period=None,
                        scope=default_scope,
                        qualifiers=None,
                        pdf_page_index=idx,
                        printed_page_number=printed,
                        bbox=hbox,
                        extraction_method=DISCLOSURE_METHOD,
                        extraction_confidence=0.95,
                    )
                )
            _, _, cur_note_num, cur_note_title, cur_note_caption_hint = max(
                spans[1:], key=lambda s: (s[1] > page.rect.width * 0.45, s[0])
            )
            cur_note_start_page = idx
        elif section == "mda":
            cur_note_num = None
            cur_note_title = None
            cur_note_start_page = None
            cur_note_caption_hint = ""
            spans = [(0.0, 0.0, None, None, "")]
        else:
            spans = [
                (
                    0.0,
                    0.0,
                    cur_note_num,
                    cur_note_title,
                    cur_note_caption_hint if cur_note_start_page != idx else "",
                )
            ]

        mid_x = page.rect.width * 0.46

        def note_for_y(
            y: float, x: float = 0.0, _spans=spans, _mid=mid_x
        ) -> tuple[str | None, str | None, str]:
            # If page has side-by-side 2-column notes, match same column first.
            has_two_cols = any(s[1] >= _mid for s in _spans[1:]) and any(
                0 < s[1] < _mid for s in _spans[1:]
            )
            picked = _spans[0]
            if has_two_cols and x >= _mid:
                # Right-column items belong to right-column notes, or fall back to left column bottom.
                left_cands = [s for s in _spans[1:] if s[1] < _mid]
                if left_cands:
                    picked = left_cands[-1]
                for sp in _spans[1:]:
                    if sp[1] >= _mid and sp[0] <= y + 2.0:
                        picked = sp
                return picked[2], picked[3], picked[4]
            for sp in _spans:
                if has_two_cols and sp[1] >= _mid:
                    continue
                if sp[0] <= y + 2.0:
                    picked = sp
            return picked[2], picked[3], picked[4]

        nar_items, subsections = _extract_narratives(
            page,
            doc,
            idx,
            printed,
            section,
            note_for_y,
            default_currency,
            default_scope,
        )
        all_items.extend(nar_items)
        all_items.extend(
            _extract_narrative_facts(
                page,
                doc,
                idx,
                printed,
                section,
                nar_items,
                default_currency,
                default_scope,
            )
        )

        if section in {"notes", "accounting_policies", "legal_regulatory"}:
            tbl_items, prev_table_state = _extract_note_tables(
                page,
                doc,
                idx,
                printed,
                section,
                note_for_y,
                subsections,
                default_currency,
                default_scale,
                default_scope,
                prev_table_state=prev_table_state,
            )
            all_items.extend(tbl_items)
        else:
            prev_table_state = None

    # Deduplicate by disclosure_id defensively
    seen_ids: set[str] = set()
    unique_items: list[DisclosureItem] = []
    for item in all_items:
        if item.disclosure_id not in seen_ids:
            seen_ids.add(item.disclosure_id)
            db.add(item)
            unique_items.append(item)

    db.flush()
    link_statement_facts(db, doc, fact_rows, unique_items, pages)


def _doc_lock(document_id: str) -> Lock:
    with _LOCKS_GUARD:
        return _DISCLOSURE_LOCKS[document_id]


def ensure_disclosures_indexed(
    db: Session, doc: Document, *, retry: bool = False
) -> str:
    """Safely & idempotently backfill disclosure_items for ready pre-Phase-16B documents.

    Never mutates or deletes existing Fact rows or doc.statements. If extraction fails,
    partial disclosure rows are rolled back and doc.disclosure_status becomes 'failed'
    so subsequent requests do not re-process repeatedly unless retry=True.
    """
    current = doc.disclosure_status
    if current == "ready" or doc.status != "ready":
        return current or "pending"
    if current == "failed" and not retry:
        return "failed"

    with _doc_lock(doc.document_id):
        db.refresh(doc)
        if doc.disclosure_status == "ready" or (
            doc.disclosure_status == "failed" and not retry
        ):
            return doc.disclosure_status
        fact_rows = list(
            db.scalars(
                select(Fact)
                .where(Fact.document_id == doc.document_id)
                .order_by(Fact.fact_id)
            )
        )
        from .pipeline import _pdf_lock

        try:
            with (
                pdf_source(doc.document_id) as local,
                _pdf_lock,
                pymupdf.open(local) as pdf,
            ):
                pages = [pg.get_text() for pg in pdf]
                if not doc.accounting_basis:
                    from .filing import basis as filing_basis
                    from .filing import cover

                    _, form = cover(pages)
                    if not doc.form:
                        doc.form = form
                    doc.accounting_basis = filing_basis(pages, doc.form)
                index_disclosures(db, doc, pdf, pages, fact_rows)
            doc.disclosure_status = "ready"
            db.commit()
            return "ready"
        except Exception:  # noqa: BLE001 - isolate disclosure failures from primary facts
            db.rollback()
            fresh = db.get(Document, doc.document_id)
            if fresh is not None:
                fresh.disclosure_status = "failed"
                db.commit()
                db.refresh(doc)
            return "failed"


from decimal import Decimal

from pydantic import BaseModel as _BaseModel

from .footnotes import HEADING, Footnote
from .footnotes import links as _footnote_links


class Part(_BaseModel):
    path: list[str]
    raw_text: str


class Disclosure(Footnote):
    breakdown: list[Part] | None = None


def reconcile(fact: Fact, text: str) -> list[Part] | None:
    """Accept only one complete, explicitly labelled total matching scale, year and value."""
    if fact.fact_type != "monetary" or fact.currency != "USD":
        return None
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    label = normalize(
        re.split(r"\s*\(notes?\b", fact.metric_raw, flags=re.IGNORECASE)[0]
    ).removeprefix("total ")
    candidates = []
    for i, line in enumerate(lines):
        caption = re.fullmatch(
            r"\(?(?:US |USD )?(?:dollars in (millions|thousands|billions)|(millions|thousands|billions) of dollars)\)?",
            line,
            re.IGNORECASE,
        )
        if not caption:
            continue
        unit = (caption[1] or caption[2]).lower()
        if (
            fact.scale
            != {"thousands": 1000, "millions": 1000000, "billions": 1000000000}[unit]
        ):
            continue
        j = i + 1
        years = []
        while j < len(lines) and re.fullmatch(r"(?:19|20)\d{2}", lines[j]):
            years.append("FY" + lines[j])
            j += 1
        if fact.period not in years or len(set(years)) != len(years) or len(years) < 2:
            continue
        parts = []
        total = Decimal(0)
        path: list[str] = []
        while j < len(lines) and len(parts) < 50:
            name = lines[j]
            j += 1
            if name.endswith(":"):
                path = [name[:-1]]
                continue
            raw = lines[j : j + len(years)]
            if (
                len(raw) != len(years)
                or parse_value(name) is not None
                or any(parse_value(x) is None for x in raw)
            ):
                break
            j += len(years)
            amount = raw[years.index(fact.period)]
            value = parse_value(amount)
            if normalize(name).startswith("total"):
                if (
                    normalize(name) == "total " + label
                    and total == value == fact.value
                    and len(parts) >= 2
                ):
                    candidates.append(parts)
                break
            parts.append(Part(path=[*path, name], raw_text=amount))
            total += value
    return candidates[0] if len(candidates) == 1 else None


def disclosures(fact: Fact, pages: list[str]) -> list[Disclosure]:
    results = []
    for note in _footnote_links(fact.metric_raw, fact.pdf_page_index, pages):
        parts = None
        if note.excerpt and note.pdf_page_index is not None:
            page = pages[note.pdf_page_index]
            start = page.find(note.excerpt)
            if start >= 0:
                end = HEADING.search(page, start + 1)
                parts = reconcile(fact, page[start : end.start() if end else None])
        results.append(Disclosure(**note.model_dump(), breakdown=parts))
    return results
