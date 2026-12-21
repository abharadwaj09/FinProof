"""Map validated question metadata to a unique set of document-owned cells."""

import re
from dataclasses import dataclass

from .metrics import normalize, taxonomy
from .models import Fact
from .question_parser.rules import STATEMENT, STATEMENTS, Parsed


@dataclass(frozen=True)
class Plan:
    ids: tuple[str, ...] = ()
    formula: str | None = None
    clarification: str | None = None


def inputs(parsed):
    metrics, years, op = parsed.metrics, parsed.periods, parsed.operation
    if op == "lookup" and len(metrics) == len(years) == 1:
        return [(metrics[0], years[0])]
    if (
        op in {"difference", "percent_change", "cagr"}
        and len(years) == 2
        and len(metrics) == 1
    ):
        ordered = sorted(years, reverse=op != "cagr")
        return [(metrics[0], y) for y in ordered]
    if (
        op in {"margin", "ratio", "difference"}
        and len(metrics) == 2
        and len(years) == 1
    ):
        return [(m, years[0]) for m in metrics]
    return []


def resolve(question: str, parsed: Parsed, rows: list[Fact], company: str) -> Plan:
    if parsed.intent in {"clarification", "unsupported"}:
        return Plan(clarification=parsed.reason)
    text = normalize(question)
    if parsed.entity and normalize(parsed.entity) not in normalize(company):
        return Plan(
            clarification="Which company do you mean? Select a filing for that company."
        )
    pairs = inputs(parsed)
    if not pairs:
        if parsed.operation in {"percent_change", "cagr", "difference"}:
            return Plan(
                clarification="Which metric and two different fiscal years should I compare?"
            )
        return Plan(
            clarification="Specify one metric for a lookup or two for a ratio or margin, and one fiscal year."
        )
    ids = []
    explicit = {STATEMENTS[m[0]] for m in STATEMENT.finditer(text)}
    if len(explicit) > 1:
        return Plan(clarification="Which single statement should I use?")
    for metric, year in pairs:
        statements = {s for s, items in taxonomy.items() if metric in items}
        if explicit:
            statements &= explicit
        elif metric == "net_income":
            # The cash-flow reconciliation repeats the income statement figure.
            statements = {"income"}
        matches = [
            f
            for f in rows
            if f.metric_normalized == metric
            and f.period == year
            and f.statement in statements
            and ("consolidated" not in text or f.scope == "consolidated")
        ]
        if not matches:
            return Plan(
                clarification=f"No matching {metric.replace('_', ' ')} for {year} in this filing. Try another metric or fiscal year."
            )
        if len(matches) > 1:
            return Plan(
                clarification="Several facts match. Which statement and scope do you mean?"
            )
        ids.append(matches[0].fact_id)
    if len(ids) == 1:
        return Plan(tuple(ids))
    op = "subtract" if parsed.operation == "difference" else parsed.operation
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", key) for key in ids):
        return Plan(clarification="Invalid fact reference. Re-extract the document.")
    return Plan(tuple(ids), f"{op}({ids[0]},{ids[1]})")
