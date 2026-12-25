"""Verify units, periods and source evidence independently of the interpreter."""

import re
from collections import defaultdict
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from decimal import Decimal, DecimalException
from pathlib import Path

import pymupdf

from app.calculation_engine.parser import Call
from app.metrics import parse_value
from app.models import Fact
from app.pipeline import _pdf_lock

from .recompute import recompute_steps


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class Sources:
    errors: dict[str, str]
    captions: dict[int, str]

    def check(self, rows: list[Fact]) -> Check:
        for f in rows:
            if f.fact_id in self.errors:
                return Check("source_text", False, self.errors[f.fact_id])
        return Check("source_text", True, f"Matched {len(rows)} PDF cells.")


PDFSource = Path | AbstractContextManager[Path]
PDF_ERRORS = (OSError, RuntimeError, ValueError, TypeError, IndexError, AssertionError)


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
                        getattr(c, "extraction_method", "") == "pymupdf.disclosures.v1"
                        for c in cells
                    ):
                        # Footnote tables often begin mid-page or continue across pages.
                        discl_cap = " ".join(
                            (getattr(c, "qualifiers", {}) or {}).get("caption", "")
                            for c in cells
                            if getattr(c, "extraction_method", "")
                            == "pymupdf.disclosures.v1"
                        )
                        captions[index] = (
                            " ".join(source_text.split()) + " " + discl_cap
                        ).lower()
                    if "₹" in source_text:
                        captions[index] = " ".join(
                            page.get_text(sort=True).split()[:150]
                        ).lower() + (
                            " inr crore"
                            if any(
                                getattr(c, "extraction_method", "")
                                == "pymupdf.disclosures.v1"
                                for c in cells
                            )
                            else ""
                        )
                    if "$" in source_text:
                        captions[index] += " $"
                except PDF_ERRORS:
                    continue
                for f in cells:
                    try:
                        box = pymupdf.Rect(f.bbox)
                        if box.is_empty or not page.rect.contains(box):
                            errors[f.fact_id] = "Invalid source box."
                            continue
                        words = page.get_text("words", clip=box, sort=True)
                        text = " ".join(w[4] for w in words)
                        if text and text == " ".join(f.raw_text.split()):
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
        cap_q = ((getattr(f, "qualifiers", {}) or {}).get("caption") or "").lower()
        target_cap = cap_q or caption
        if f.currency == "INR":
            return (
                f.fact_type == "monetary"
                and f.scale == 10000000
                and bool(re.search(r"(?:₹|inr).*?crore\b|\bcrore\b", target_cap))
                and not re.search(r"usd|\$", cap_q)
            )
        if f.fact_type in {"monetary", "per_share"} and (
            f.currency != "USD"
            or re.search(r"\b(?:inr|crore|lakh)\b|₹", cap_q)
            or not re.search(
                r"\$|\busd\b|dollars|millions|thousands|billions", target_cap
            )
        ):
            return False
        if f.fact_type in {"percent", "ratio", "per_share"}:
            return f.scale == 1
        match = re.search(r"\b(thousands|millions|billions)\b", target_cap)
        return (
            match is not None
            and f.scale
            == {
                "thousands": 1000,
                "millions": 1000000,
                "billions": 1000000000,
            }[match[1]]
        )
    if f.currency == "INR":
        return (
            f.fact_type == "monetary"
            and f.scale == 10000000
            and bool(re.search(r"(?:₹|inr)\s*crore\b", caption))
            and not re.search(r"usd|\$", caption)
        )
    if f.fact_type in {"monetary", "per_share"} and (
        f.currency != "USD"
        or re.search(
            r"\b(?:cad|aud|eur|gbp|inr|canadian|australian|crore|lakh)\b|[₹€£]", caption
        )
    ):
        return False
    extracted = (f.extraction_method or "").startswith("pymupdf.")
    if (
        extracted
        and f.fact_type in {"per_share", "monetary"}
        and not re.search(r"\$|\busd\b|dollars", caption)
    ):
        return False
    if f.fact_type in {"percent", "ratio", "per_share"}:
        return f.scale == 1
    if (
        f.fact_type == "count"
        and "shares" in caption
        and len(re.findall(r"\b(?:thousands|millions|billions)\b", caption)) > 1
    ):
        caption = caption.partition("shares")[2]
    match = re.search(r"\b(thousands|millions|billions)\b", caption)
    return (
        (not match and not extracted)
        or match is not None
        and f.scale
        == {"thousands": 1000, "millions": 1000000, "billions": 1000000000}[match[1]]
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


def valid_scope(op, rows, child_calls=False, compatible_children=False):
    if (
        len({(f.document_id, f.company, f.scope, f.restated) for f in rows}) != 1
        or len(
            {
                f.reporting_basis
                for f in rows
                if f.reporting_basis not in {"unspecified", "disclosed"}
            }
        )
        > 1
    ):
        return False
    if any(not f.scope or not f.statement for f in rows):
        return False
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


def dimension(op, children):
    if None in children:
        return None
    a, b = children[:2]
    if op == "multiply":
        if a[0] == "ratio":
            return b
        if b[0] == "ratio":
            return a
        if {a[0], b[0]} == {"per_share", "count"}:
            return ("monetary", a[1] if a[0] == "per_share" else b[1])
        return None
    if len(set(children)) != 1:
        return None
    if op == "subtract" and a[0] in {"percent", "percentage_points"}:
        return ("percentage_points", None)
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
    }[kind]


def _skeleton(node, facts: dict[str, Fact]):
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


def verify(
    tree: Call,
    facts: dict[str, Fact],
    path: PDFSource,
    result: Decimal | None,
    *,
    sources: Sources | None = None,
    result_units: tuple[str, str] | None = None,
    expected_steps: list | None = None,
) -> list[Check]:
    keys = list(dict.fromkeys(tree.references()))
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
    evidence = sources or read_sources(path, rows)
    source, captions = evidence.check(rows), evidence.captions
    checks.append(source)
    periods = True
    scopes = True

    def inspect(node):
        nonlocal periods, scopes
        if isinstance(node, str):
            f = facts[node]
            return f.fact_type, f.currency
        inputs = [facts[key] for key in node.references()]
        has_calls = any(isinstance(child, Call) for child in node.args)
        compat = False
        if has_calls:
            child_skels = [_skeleton(child, facts) for child in node.args]
            compat = (
                all(isinstance(child, Call) for child in node.args)
                and len(set(child_skels)) == 1
            )
        periods &= valid_period(
            node.op, inputs, child_calls=has_calls, compatible_children=compat
        )
        scopes &= valid_scope(
            node.op, inputs, child_calls=has_calls, compatible_children=compat
        )
        return dimension(node.op, [inspect(child) for child in node.args])

    output = inspect(tree)
    units = output is not None and all(
        valid_unit(f, captions.get(f.pdf_page_index, "")) for f in rows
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
    if not all(check.passed for check in checks[:-1]):
        return "insufficient_evidence"
    return "verified" if checks[-1].passed else "verified_with_caveats"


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
