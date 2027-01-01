"""Statement geometry and deterministic fact construction. Caller owns the PDF."""

import itertools
import re
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from .disclosures import index_disclosures
from .filing import basis as filing_basis
from .filing import caption as statement_caption
from .filing import cover, currency, has_consolidated_note
from .metrics import DASHES, lookup, parse_value, units
from .models import Document, Fact
from .question_parser.scope import company_names

TITLES = {
    "income": r"income statements?|statements? of (?:operations|income|earnings|profit and loss)",
    "balance": r"balance sheets?|financial position|statements? of financial position",
    "cash_flow": r"cash flows? statements?|statements? of cash flows?",
}
METHOD = "pymupdf.tables.v1"


def _page_words(page):
    raw = page.get_text("words", sort=True)
    if not raw:
        return raw
    merged = []
    i = 0
    while i < len(raw):
        w = list(raw[i])
        # Merge standalone sign before Swiss/IFRS thin-space number (e.g. "–" + "12" -> "–\u200512").
        if (
            i + 1 < len(raw)
            and abs(w[1] - raw[i + 1][1]) <= 2.0
            and 0.0 <= raw[i + 1][0] - w[2] <= 5.5
            and re.fullmatch(r"[+\-−–]", w[4])
            and re.fullmatch(r"\d{1,3}", raw[i + 1][4])
        ):
            nxt = raw[i + 1]
            w[4] = f"{w[4]}\u2005{nxt[4]}"
            w[2] = max(w[2], nxt[2])
            w[3] = max(w[3], nxt[3])
            i += 1
        # Merge Swiss/IFRS thin-space thousands groups (e.g. "50" + "317" -> "50\u2005317").
        while (
            i + 1 < len(raw)
            and abs(w[1] - raw[i + 1][1]) <= 2.0
            and 0.0 <= raw[i + 1][0] - w[2] <= 5.5
            and re.fullmatch(r"(?:[+\-−–]\u2005?)?\d{1,3}", w[4])
            and re.fullmatch(r"\d{3}", raw[i + 1][4])
        ):
            nxt = raw[i + 1]
            w[4] = f"{w[4]}\u2005{nxt[4]}"
            w[2] = max(w[2], nxt[2])
            w[3] = max(w[3], nxt[3])
            i += 1
        merged.append(tuple(w))
        i += 1
    return merged


def locate(text: str, allow_condensed: bool = True):
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    for i, line in enumerate(lines[:8]):
        if re.search(
            r"\b(?:notes? to|index to|analysis of|unaudited)\b", line, re.IGNORECASE
        ):
            continue
        # Permit a company prefix only at a consolidated title boundary.
        title = re.sub(
            r"^.*?\bconsolidated ", "consolidated ", line, flags=re.IGNORECASE
        )
        for continuation in ["", *lines[i + 1 : i + 3]]:
            candidate = (title + " " + continuation).strip()
            candidate = re.sub(
                r"\s+(?:for the years? ended|at december|as of)\b.*$",
                "",
                candidate,
                flags=re.IGNORECASE,
            ).strip()
            if not allow_condensed and re.search(
                r"\bcondensed\b", candidate, re.IGNORECASE
            ):
                continue
            if re.fullmatch(
                r"consolidated results of operations", candidate, re.IGNORECASE
            ) and re.search(r"\bstatement\s+1\b", text[:400], re.IGNORECASE):
                return "income"
            for name, pattern in TITLES.items():
                if re.fullmatch(
                    r"(?:(?:condensed|consolidated) )*(?:" + pattern + r")",
                    candidate,
                    re.IGNORECASE,
                ):
                    return name
                # Handle PDF glyph-kerning splits inside headings (e.g. "statem ent")
                condensed_cand = re.sub(r"[\s\u00a0\u2000-\u200b]+", "", candidate)
                condensed_pat = pattern.replace(" ", "")
                if re.fullmatch(
                    r"(?:condensed|consolidated)*(?:" + condensed_pat + r")",
                    condensed_cand,
                    re.IGNORECASE,
                ):
                    return name
    return None


def footer(page):
    for block in reversed(page.get_text("blocks", sort=True)):
        if block[1] < page.rect.height * 0.68:
            continue
        match = re.search(
            r"(?:^|\||\bpage\s+)\s*(\d{1,4})\s*$", block[4], re.IGNORECASE
        )
        if match:
            return int(match[1])
    return None


def column_radius(centers, width):
    # Leave a gap around column midpoints so a tie never picks a year.
    return 0.47 * min(
        (b - a for a, b in itertools.pairwise(centers)), default=width / 6
    )


def periods(page):
    words = _page_words(page)
    candidates = [
        w
        for w in words
        if re.fullmatch(r"(?:FY)?(?:19|20)\d\d", w[4], re.IGNORECASE)
        and w[1] < 0.42 * page.rect.height
    ]
    if not candidates:
        return []
    # Score a header only on complete, aligned rows below it. A date
    # caption can contain the same years on the opposite side of the page.
    bands = []
    for word in sorted(candidates, key=lambda w: w[1]):
        if not bands or word[1] - bands[-1][0][1] >= 4:
            bands.append([])
        bands[-1].append(word)
    rows = []
    for word in sorted(words, key=lambda w: w[1]):
        if parse_value(word[4]) is None:
            continue
        if not rows or word[1] - rows[-1][0][1] > 3:
            rows.append([])
        rows[-1].append(word)
    ranked = []
    for group in bands:
        group.sort()
        if len({w[4][-4:] for w in group}) != len(group):
            continue
        centers = [(w[0] + w[2]) / 2 for w in group]
        radius = column_radius(centers, page.rect.width)
        support = 0
        for row in rows:
            if row[0][1] < group[0][3] - 2 or row[0] in candidates:
                continue
            points = [(w[0] + w[2]) / 2 for w in row]
            if all(sum(abs(x - c) < radius for x in points) == 1 for c in centers):
                support += 1
        if support:
            ranked.append(((len(group), support), group))
    if not ranked:
        return []
    best = max(score for score, _ in ranked)
    winners = [group for score, group in ranked if score == best]
    if len(winners) != 1:
        return []
    band = winners[0]
    # Retain exact year-end dates when they are printed above the grid.
    prefix = " ".join(w[4] for w in words if w[1] < band[0][1] - 4)
    dated = {}
    for match in re.finditer(r"\b[A-Za-z]+ \d{1,2}, (?:19|20)\d{2}\b", prefix):
        try:
            dt = datetime.strptime(match[0], "%B %d, %Y").date()
        except ValueError:
            continue
        dated.setdefault(str(dt.year), set()).add(dt)
    shared = " ".join(v[4] for v in words if band[0][1] - 28 <= v[1] <= band[0][1] + 3)
    dates = re.findall(r"([A-Za-z]+) (\d{1,2}),", shared)
    result = []
    for w in sorted(band):
        year = w[4][-4:]
        center = (w[0] + w[2]) / 2
        context = [
            v
            for v in words
            if w[1] - 20 <= v[1] <= w[1] + 2 and center - 85 < v[0] < center + 26
        ]
        end = None
        for month, day in itertools.pairwise(context):
            if not day[4].rstrip(",").isdigit():
                continue
            try:
                end = datetime.strptime(
                    f"{month[4]} {day[4].rstrip(',')} {year}", "%B %d %Y"
                ).date()
            except ValueError:
                continue
        if not end and len(dated.get(year, ())) == 1:
            end = next(iter(dated[year]))
        if not end and len(dates) == 1:
            try:
                end = datetime.strptime(" ".join((*dates[0], year)), "%B %d %Y").date()
            except ValueError:
                pass
        result.append((center, w[3], "FY" + year, end))
    return result


def column_superheaders(page, columns):
    """Detect merged/multi-level superheaders (e.g., Restated / Original) above year columns."""
    if not columns:
        return {}
    words = page.get_text("words", sort=True)
    centers = [c[0] for c in columns]
    radius = column_radius(centers, page.rect.width)
    out = {}
    for center, col_bottom, period, _ in columns:
        band = [
            w[4]
            for w in words
            if col_bottom - 44 <= w[1] <= col_bottom - 9
            and abs((w[0] + w[2]) / 2 - center) <= max(radius * 1.15, 42)
        ]
        # Also catch wide merged headers centered across multiple adjacent columns.
        header_txt = " ".join(band).strip()
        low = header_txt.lower()
        is_restated = bool(
            re.search(r"\b(?:as\s+)?(?:restated|revised)\b", low)
            and not re.search(r"\bpreviously\s+reported\b", low)
        )
        is_original = bool(
            re.search(
                r"\b(?:previously\s+reported|as\s+(?:originally\s+)?reported|original)\b",
                low,
            )
        )
        out[period] = {
            "superheader": header_txt or None,
            "restated": is_restated,
            "basis_tag": "restated"
            if is_restated
            else ("original" if is_original else None),
        }
    return out


def grids(page, header_bottom):
    tables = page.find_tables().tables
    if not tables:
        return page.find_tables(strategy="text").tables
    first = min(tables, key=lambda t: t.bbox[1])
    left, top, right, _ = first.bbox
    if top - header_bottom > 6:
        # Alternating row shading may leave the first row outside the grid.
        edges = {cell[i] for cell in first.cells for i in (0, 2)}
        lines = [((left, header_bottom), (right, header_bottom))]
        lines.extend(((x, header_bottom), (x, top)) for x in edges)
        return page.find_tables(add_lines=lines).tables
    return tables


def cash_section(previous, label):
    # Subheadings such as changes in working capital belong to the parent activity.
    match = re.fullmatch(
        r"(?:cash flows? from )?(operating|investing|financing) activities:?",
        label,
        re.IGNORECASE,
    )
    if match:
        return match[1].lower()
    if re.match(
        r"(?:increase/.*|net change in|cash, cash equivalents).*cash equivalents",
        label,
        re.IGNORECASE,
    ):
        return None
    return previous


def aligned_rows(page, columns, bottom):
    # Fragmented grids often contain only the shaded rows. Match a complete
    # band of amounts to ordered year columns, excluding note references.
    centers = [c[0] for c in columns]
    gap = min(b - a for a, b in itertools.pairwise(centers))
    lines = []
    for word in sorted(_page_words(page), key=lambda w: w[1]):
        if word[1] < bottom - 2:
            continue
        if not lines or word[1] - lines[-1][0][1] > 2:
            lines.append([])
        lines[-1].append(word)
    for line in lines:
        line.sort()
        nums = [
            w
            for w in line
            if w[2] > centers[0] - gap * 0.45 and parse_value(w[4]) is not None
        ]
        if nums:
            if len(nums) != len(columns) or any(
                abs((w[0] + w[2]) / 2 - x) > gap * 0.49 for w, x in zip(nums, centers)
            ):
                continue
            label = [w for w in line if w[2] <= nums[0][0] and w[4] != "$"]
        else:
            label = line
        if not label or not re.search("[A-Za-z]", label[0][4]):
            continue
        box = [
            min(w[0] for w in label),
            min(w[1] for w in label),
            max(w[2] for w in label),
            max(w[3] for w in label),
        ]
        yield [
            (" ".join(w[4] for w in label), box),
            *((w[4], list(w[:4])) for w in nums),
        ]


def grid_rows(table):
    for row, items in zip(table.rows, table.extract()):
        yield list(zip(items, row.cells))


def row_label(items, words):
    # Read whole words across artificial grid cuts. Keep the underlying
    # grid cells intact for the audit and for PDF highlights.
    first, box = items[0]
    label = " ".join((first or "").split())
    if not box:
        return label
    fragments = [box]
    for raw, rect in items[1:]:
        if not rect or not raw:
            continue
        if raw.strip() == "$" or parse_value(raw) is not None:
            break
        fragments.append(rect)
    if len(fragments) == 1:
        # A detected grid can start inside the first label word. Recover only
        # a short clipped prefix when the complete source word crosses that
        # precise boundary and the remaining label is exactly unchanged.
        selected = [
            w
            for w in words
            if box[0] <= (w[0] + w[2]) / 2 < box[2]
            and box[1] <= (w[1] + w[3]) / 2 < box[3]
        ]
        if selected:
            candidate = " ".join(w[4] for w in selected)
            prefix_length = len(candidate) - len(label)
            first_word = selected[0]
            if (
                0 < prefix_length <= 3
                and label
                and first_word[0] < box[0] < first_word[2]
                and prefix_length < len(first_word[4])
                and candidate.endswith(label)
                and candidate[:prefix_length].isalpha()
            ):
                return candidate
        return label
    right = fragments[-1][2]
    selected = [
        w[4]
        for w in words
        if box[0] <= (w[0] + w[2]) / 2 < right and box[1] <= (w[1] + w[3]) / 2 < box[3]
    ]
    return " ".join(selected)


_EPS_HEADING_RE = re.compile(
    r"\b(?:earnings|net\s+income|net\s+earnings|income|loss)"
    r"(?:\s*\([^)]*\))?"
    r"(?:\s+attributable\s+to\s+(?P<entity>[^,]+?))?"
    r"\s+per\s+(?:common\s+|basic\s+|diluted\s+)?share\b",
    re.IGNORECASE,
)
_SHARES_HEADING_RE = re.compile(
    r"\bweighted[- ]average\b.*\bshares?\b|\bshares?\s+used\s+in\s+computing\b",
    re.IGNORECASE,
)
_SHARES_FOR_EPS_RE = re.compile(
    r"\bshares?\s+used\s+in\s+(?:computing|calculating)\b",
    re.IGNORECASE,
)
_EXCLUDED_EPS_CONTEXT_RE = re.compile(
    r"\b(?:continuing|discontinued)\s+operations?\b"
    r"|\bsegments?\b"
    r"|\bnon[- ]?controlling\b"
    r"|\bsubsidiar(?:y|ies)\b",
    re.IGNORECASE,
)
_INLINE_EPS_RE = re.compile(
    r"^(?:net\s+)?(?:earnings|income)(?:\s*\([^)]*\))?"
    r"\s+per\s+(?:common\s+)?share"
    r"(?:\s+attributable\s+to\s+(?P<entity>.+?))?"
    r"\s*[—–\-:,]\s*(?P<kind>basic|diluted)$",
    re.IGNORECASE,
)


def _basic_diluted_context(label: str, company: str = "") -> str | None:
    """Classify an income-statement subheading for child Basic/Diluted rows.

    Returns 'eps', 'shares', 'ambiguous', or None. Never guesses from bare,
    unrelated, continuing/discontinued-operations, segment, or non-parent headings.
    """
    cleaned = re.sub(
        r"\s*(?:\((?:\d+|[a-z])\))?\s*:?\s*$", "", label.strip(), flags=re.IGNORECASE
    )
    if not cleaned:
        return None
    if _EXCLUDED_EPS_CONTEXT_RE.search(cleaned):
        return "ambiguous"
    eps_match = _EPS_HEADING_RE.search(cleaned)
    is_eps = bool(eps_match)
    is_shares = bool(_SHARES_HEADING_RE.search(cleaned))
    if is_eps and is_shares:
        if _SHARES_FOR_EPS_RE.search(cleaned) and not re.search(
            r"\band\s+weighted[- ]average\b", cleaned, re.IGNORECASE
        ):
            return "shares"
        return "ambiguous"
    if is_eps:
        ent = eps_match.group("entity")
        if ent and not (company and company_names(company) & company_names(ent)):
            return "ambiguous"
        return "eps"
    if is_shares:
        return "shares"
    return None


def extract(
    page,
    text,
    statement,
    doc,
    form=None,
    *,
    consolidated_filing=False,
    accounting_basis="unspecified",
):
    columns = periods(page)
    caption = statement_caption(text)
    denomination = currency(caption, text, form)
    printed = footer(page)
    record = {
        "statement": statement,
        "form": form,
        "pdf_page_index": page.number,
        "printed_page_number": printed,
        "caption": caption,
        "periods": [column[2] for column in columns],
        "cells": [],
    }
    facts = []
    bottom = max((col[1] for col in columns), default=0)
    section = ""
    activity = None
    if not columns or not re.search(
        r"\b(thousands?|millions?|billions?|crore)\b", caption, re.IGNORECASE
    ):
        return record, []
    radius = column_radius([c[0] for c in columns], page.rect.width)
    tables = grids(page, bottom)
    words = _page_words(page)
    has_thin_space_nums = any(
        re.search(r"\d[\u2005\u2009\u202f]\d", w[4]) for w in words
    )
    has_merged_period_cells = len(columns) > 1 and any(
        isinstance(raw, str)
        and parse_value(raw) is None
        and len(re.findall(r"\d[\d,.]*", raw)) >= 2
        for table in tables
        for row in grid_rows(table)
        for raw, _ in row[1:]
    )
    if len(columns) > 1 and (
        denomination == "INR"
        or not tables
        or max(t.row_count for t in tables) < 4
        or re.search(r"note\s+reference", caption, re.IGNORECASE)
        or has_thin_space_nums
        or has_merged_period_cells
    ):
        groups = [aligned_rows(page, columns, bottom)]
    else:
        groups = [grid_rows(table) for table in tables]
    col_meta = column_superheaders(page, columns)
    record["column_headers"] = {col[2]: col_meta.get(col[2], {}) for col in columns}
    for number, group in enumerate(groups):
        table_id = f"{statement}:{page.number}:{number}"
        row_stack = []
        bd_context = None
        for row, items in enumerate(group):
            label = row_label(items, words)
            # Supplementary tables may repeat the fiscal header on the same
            # page. Do not blend those rows into the primary statement.
            if (
                facts
                and len(columns) >= 2
                and {c[2][2:] for c in columns}.issubset(
                    {str(value).strip() for value, _ in items}
                )
            ):
                return record, facts
            if statement == "cash_flow":
                activity = cash_section(activity, label)
            if label.endswith(":"):
                section = label
            label_box = items[0][1] if items else None
            label_x = float(label_box[0]) if label_box else 0.0
            has_row_nums = any(
                c_idx > 0 and isinstance(raw, str) and parse_value(raw) is not None
                for c_idx, (raw, _) in enumerate(items)
            )
            row_bd_context = None
            if statement == "income":
                if not has_row_nums:
                    ctx = _basic_diluted_context(label, doc.company or "")
                    if ctx is not None:
                        bd_context = None if ctx == "ambiguous" else ctx
                    elif label:
                        # Any unrelated non-numeric heading terminates scope.
                        bd_context = None
                else:
                    clean_bd = re.sub(
                        r"\s*\((?:notes? [^)]*|[a-z]|\d+)\)\s*$",
                        "",
                        label,
                        flags=re.IGNORECASE,
                    )
                    clean_bd = re.sub(r"[\s:.,]+", "", clean_bd).lower()
                    if bd_context in ("eps", "shares") and clean_bd in (
                        "basic",
                        "diluted",
                    ):
                        row_bd_context = bd_context
                    else:
                        # Any unrelated numeric row terminates heading scope.
                        bd_context = None
            if label and not has_row_nums:
                while row_stack and row_stack[-1][0] >= label_x - 3.0:
                    row_stack.pop()
                row_stack.append((label_x, label.rstrip(":")))
                row_path = " > ".join(name for _, name in row_stack)
            else:
                active_parents = [
                    name
                    for px, name in row_stack
                    if px < label_x - 3.0 or name != label
                ]
                row_path = (
                    " > ".join([*active_parents, label]) if active_parents else label
                )
            for col, (raw, box) in enumerate(items):
                if box is None:
                    continue
                cell = {
                    "table_id": table_id,
                    "row": row,
                    "col": col,
                    "bbox": list(box),
                    "raw_text": raw or "",
                    "row_path": row_path,
                }
                record["cells"].append(cell)
                if (
                    not columns
                    or not col
                    or not label
                    or box[1] < bottom - 2
                    or not raw
                ):
                    continue
                value = parse_value(raw)
                if value is None:
                    continue
                clean = re.sub(
                    r"\s*\((?:notes? [^)]*|[a-z])\)$", "", label, flags=re.IGNORECASE
                )
                if re.search(r"note\s+reference", caption, re.IGNORECASE) or re.search(
                    r"\bnotes?\b", text[:600], re.IGNORECASE
                ):
                    stripped = re.sub(r"\s+\d{1,2}(?:\.\d+)?$", "", clean)
                    if stripped:
                        clean = stripped
                if denomination == "INR":
                    clean = re.sub(r"\s+\d+(?:\.\d+)+$", "", clean)
                metric = lookup(statement, section, clean)
                if statement == "income":
                    if clean.lower() == "net sales" and re.search(
                        r"\btotal revenues?\b", text, re.IGNORECASE
                    ):
                        metric = "net_sales_excluding_other_income"
                    if re.fullmatch(
                        r"(?:consolidated )?net income(?: \(loss\))? attributable to .+",
                        clean,
                        re.IGNORECASE,
                    ) and company_names(doc.company) & company_names(
                        re.split("attributable to ", clean, flags=re.IGNORECASE)[1]
                    ):
                        metric = "net_income"
                    if re.fullmatch("consolidated net income", clean, re.IGNORECASE):
                        metric = "income_including_noncontrolling_interests"
                    if re.fullmatch("profit", clean, re.IGNORECASE) and not metric:
                        metric = "net_income"
                    if not metric and row_bd_context in ("eps", "shares"):
                        clean_bd = re.sub(r"[\s:.,]+", "", clean).lower()
                        if clean_bd in ("basic", "diluted"):
                            metric = f"{row_bd_context}_{clean_bd}"
                    if not metric and (
                        m_eps := _INLINE_EPS_RE.fullmatch(clean.strip())
                    ):
                        ent = m_eps.group("entity")
                        if not ent or (
                            doc.company
                            and company_names(doc.company) & company_names(ent)
                        ):
                            metric = f"eps_{m_eps.group('kind').lower()}"
                kind, scale = units(caption, metric, raw)
                center = (box[0] + box[2]) / 2
                matches = [c for c in columns if abs(c[0] - center) < radius]
                if len(matches) != 1:
                    continue
                _, _, period, end = matches[0]
                is_restated = bool(col_meta.get(period, {}).get("restated"))
                confidence = (
                    100
                    - 20 * (metric is None)
                    - 10 * (end is None)
                    - 10 * (raw.strip() in DASHES)
                )
                if kind == "monetary" and not re.search(
                    "millions|thousands|billions", caption, re.IGNORECASE
                ):
                    confidence -= 10
                identity = f"{doc.document_id}/{table_id}/{row}/{col}"
                scope_val = (
                    "company"
                    if re.search(
                        r"\b(?:parent company[- ]only|standalone|unconsolidated)\b",
                        caption.lower() + " " + text[:400].lower(),
                    )
                    else (
                        "consolidated"
                        if ("consolidated" in caption.lower() or consolidated_filing)
                        else "company"
                    )
                )
                facts.append(
                    Fact(
                        **{k: v for k, v in cell.items() if k != "row_path"},
                        fact_id=str(uuid5(NAMESPACE_URL, identity)),
                        document_id=doc.document_id,
                        company=doc.company,
                        statement=statement,
                        section=activity
                        if statement == "cash_flow"
                        else (section.rstrip(":") or None),
                        metric_raw=label,
                        metric_normalized=metric,
                        value=value,
                        scale=scale,
                        currency=denomination
                        if kind in ("monetary", "per_share")
                        else None,
                        fact_type=kind,
                        period=period,
                        period_end_date=end,
                        period_type="instant" if statement == "balance" else "duration",
                        scope=scope_val,
                        reporting_basis=accounting_basis or "unspecified",
                        restated=is_restated,
                        pdf_page_index=page.number,
                        printed_page_number=printed,
                        extraction_method=METHOD,
                        extraction_confidence=confidence / 100,
                    )
                )
    return record, facts


def index_statements(engine, document_id, pdf, pages):
    with Session(engine) as db:
        doc = db.get(Document, document_id)
        if doc is None:
            return
        doc.company, form = cover(pages)
        doc.form = form
        acct_basis = filing_basis(pages, form)
        consolidated_filing = has_consolidated_note(pages, form)
        doc.accounting_basis = acct_basis
        if not doc.source_provenance:
            from .seed import DIGEST

            doc.source_provenance = (
                "seeded_sample" if doc.sha256 == DIGEST else "uploaded_pdf"
            )
        records = []
        facts = []
        seen_non_condensed: set[str] = set()
        pending_by_stmt: list[tuple[str, bool, object, list]] = []
        for index, text in enumerate(pages):
            if form == "integrated annual report":
                if "crore" not in text.lower():
                    continue
                text = pdf[index].get_text(sort=True)
                if not re.search(r"^consolidated ", text.lstrip(), re.IGNORECASE):
                    continue
            allow_cond = form not in {
                "10-K",
                "20-F",
                "40-F",
                "integrated annual report",
            }
            statement = locate(text, allow_condensed=allow_cond)
            if (
                not statement
                and form
                and re.search(
                    r"consolidated (?:statements?|balance sheets?|income statements?|results of operations|financial position)",
                    text,
                    re.IGNORECASE,
                )
                and re.search(
                    r"\b(?:thousands|millions|billions)\b", text, re.IGNORECASE
                )
            ):
                # Content-stream order may put a footer or the table first.
                top = pdf[index].get_text(sort=True)
                if locate(top, allow_condensed=allow_cond):
                    statement = locate(top, allow_condensed=allow_cond)
                    text = top
            if statement:
                record, rows = extract(
                    pdf[index],
                    text,
                    statement,
                    doc,
                    form,
                    consolidated_filing=consolidated_filing,
                    accounting_basis=acct_basis,
                )
                if not rows:
                    continue
                is_cond = bool(re.search(r"\bcondensed\b", text[:600], re.IGNORECASE))
                if not is_cond:
                    seen_non_condensed.add(statement)
                pending_by_stmt.append((statement, is_cond, record, rows))
        for statement, is_cond, record, rows in pending_by_stmt:
            if is_cond and statement in seen_non_condensed:
                continue
            records.append(record)
            facts.extend(rows)
        # Retain stable primary keys for relations and citations on a repeat run.
        existing = {
            f.fact_id: f
            for f in db.scalars(
                select(Fact).filter_by(
                    document_id=document_id, extraction_method=METHOD
                )
            )
        }
        for fact in facts:
            if fact.fact_id in existing:
                db.merge(fact)
            else:
                db.add(fact)
        db.flush()
        try:
            index_disclosures(db, doc, pdf, pages, facts)
            doc.disclosure_status = "ready"
        except Exception:  # noqa: BLE001 - preserve statement extraction if disclosures fail
            db.rollback()
            for fact in facts:
                if fact.fact_id in existing:
                    db.merge(fact)
                else:
                    db.add(fact)
            doc.disclosure_status = "failed"
        dated = sorted(
            [(f.period, f.period_end_date) for f in facts if f.period_end_date],
            key=lambda p: p[0],
            reverse=True,
        )
        if dated:
            doc.fiscal_year, doc.fiscal_period_end = dated[0]
        else:
            fy_only = sorted(
                {f.period for f in facts if re.fullmatch(r"FY\d{4}", f.period or "")},
                reverse=True,
            )
            doc.fiscal_year = fy_only[0] if fy_only else None
        currencies = {
            f.currency for f in facts if f.currency and f.fact_type == "monetary"
        }
        doc.currency = next(iter(currencies)) if len(currencies) == 1 else None
        scopes = {f.scope for f in facts if f.scope}
        doc.reporting_scope = (
            "consolidated"
            if "consolidated" in scopes
            else (next(iter(scopes)) if len(scopes) == 1 else None)
        )
        doc.statements = records
        doc.page_text = pages
        doc.status = "ready"
        doc.progress = 100
        doc.error = None
        db.commit()
