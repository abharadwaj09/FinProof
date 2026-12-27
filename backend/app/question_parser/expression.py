"""Typed, bounded expression-tree contract for multi-hop question plans."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ExprOp = Literal[
    "add",
    "subtract",
    "multiply",
    "divide",
    "percent_change",
    "cagr",
    "average",
    "ratio",
    "margin",
]
StatementName = Literal["income", "balance", "cash_flow"]
ConstValue = Literal["1", "360", "365"]
ConstUnit = Literal["scalar", "days"]

ALLOWED_CONSTANTS: frozenset[tuple[ConstValue, ConstUnit]] = frozenset(
    {
        ("1", "scalar"),
        ("360", "days"),
        ("365", "days"),
    }
)

MAX_EXPR_DEPTH = 6
MAX_EXPR_NODES = 15
MAX_EXPR_OPERANDS = 8
MAX_EXPR_CONSTANTS = 8
# Preserve the existing maximum combined fact/constant leaf count while allowing
# the same evidence reference to occur in more than one calculation step.
MAX_EXPR_LEAVES = MAX_EXPR_OPERANDS + MAX_EXPR_CONSTANTS

COMPONENT_PARENTS: dict[str, frozenset[str]] = {
    "revenue": frozenset({"product_revenue", "service_revenue"}),
    "cost_of_revenue": frozenset({"product_cost", "service_cost"}),
    "operating_expenses": frozenset(
        {"research_and_development", "selling_general_administrative"}
    ),
    "current_assets": frozenset(
        {
            "cash",
            "current_securities",
            "receivables",
            "inventory",
            "prepaid_expenses",
            "vendor_non_trade_receivables",
            "other_current_assets",
        }
    ),
    "current_liabilities": frozenset(
        {
            "payables",
            "current_debt",
            "short_term_borrowings",
            "commercial_paper",
            "deferred_revenue",
            "other_current_liabilities",
        }
    ),
    "total_assets": frozenset({"current_assets", "noncurrent_assets"}),
    "total_debt": frozenset(
        {
            "current_debt",
            "noncurrent_debt",
            "commercial_paper",
            "short_term_borrowings",
            "lease_liabilities",
        }
    ),
    "total_liabilities": frozenset(
        {
            "current_liabilities",
            "noncurrent_liabilities",
            "current_debt",
            "noncurrent_debt",
            "commercial_paper",
            "short_term_borrowings",
            "lease_liabilities",
            "total_debt",
        }
    ),
}


class ConstNode(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["const"] = "const"
    value: ConstValue
    unit: ConstUnit

    @model_validator(mode="after")
    def validate_constant_pair(self) -> ConstNode:
        if (self.value, self.unit) not in ALLOWED_CONSTANTS:
            raise ValueError(
                f"Constant ({self.value!r}, {self.unit!r}) is not allowed. "
                "Allowed constants: const(1, scalar), const(360, days), const(365, days)."
            )
        return self


class LeafRef(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["leaf"] = "leaf"
    metric: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")
    period: str = Field(min_length=6, max_length=6, pattern=r"^FY[0-9]{4}$")
    statement: StatementName | None = None
    role: str | None = Field(default=None, max_length=40)


class ExprNode(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["call"] = "call"
    op: ExprOp
    args: list[ExprNode | LeafRef | ConstNode] = Field(
        min_length=2, max_length=MAX_EXPR_OPERANDS
    )

    @model_validator(mode="after")
    def validate_bounds(self) -> ExprNode:
        stats = {"nodes": 0, "leaves": 0, "constants": 0}
        references: set[tuple[str, str, StatementName | None]] = set()

        def walk(node: ExprNode | LeafRef | ConstNode, depth: int) -> None:
            if depth > MAX_EXPR_DEPTH:
                raise ValueError(f"Expression exceeds max depth {MAX_EXPR_DEPTH}.")
            if isinstance(node, (LeafRef, ConstNode)):
                stats["leaves"] += 1
                if stats["leaves"] > MAX_EXPR_LEAVES:
                    raise ValueError(
                        f"Expression exceeds max leaves {MAX_EXPR_LEAVES}."
                    )
            if isinstance(node, ConstNode):
                stats["constants"] += 1
                if stats["constants"] > MAX_EXPR_CONSTANTS:
                    raise ValueError(
                        f"Expression exceeds max constants {MAX_EXPR_CONSTANTS}."
                    )
                return
            if isinstance(node, LeafRef):
                # Match resolution's binding key; role labels do not create evidence.
                references.add((node.metric, node.period, node.statement))
                if len(references) > MAX_EXPR_OPERANDS:
                    raise ValueError(
                        f"Expression exceeds max operands {MAX_EXPR_OPERANDS}."
                    )
                return
            stats["nodes"] += 1
            if stats["nodes"] > MAX_EXPR_NODES:
                raise ValueError(f"Expression exceeds max nodes {MAX_EXPR_NODES}.")
            if node.op != "average" and len(node.args) != 2:
                raise ValueError(f"Operation '{node.op}' requires exactly 2 arguments.")
            if node.op in {"percent_change", "cagr"} and any(
                isinstance(child, (ExprNode, ConstNode)) for child in node.args
            ):
                raise ValueError(f"Operation '{node.op}' requires direct fact leaves.")
            for child in node.args:
                walk(child, depth + 1)

        walk(self, 1)
        return self


ExprNode.model_rebuild()


def iter_leaves(node: ExprNode | LeafRef | ConstNode) -> list[LeafRef]:
    if isinstance(node, ConstNode):
        return []
    if isinstance(node, LeafRef):
        return [node]
    leaves: list[LeafRef] = []
    for child in node.args:
        leaves.extend(iter_leaves(child))
    return leaves


def has_double_counting(metrics: list[str]) -> bool:
    seen = set(metrics)
    for parent, children in COMPONENT_PARENTS.items():
        if parent in seen and seen.intersection(children):
            return True
    return False


_EXCLUDED_STOPWORDS = (
    " and ",
    " or ",
    " for ",
    " in ",
    " of ",
    " from ",
    " to ",
    " compared ",
    " vs ",
    " versus ",
    " between ",
    " across ",
    " in fy",
    " fy",
)


def unsupported_exclusion_or_inclusion_error(
    text: str, used_metrics: list[str]
) -> str | None:
    """Validate explicit excluding/without/including qualifiers against used facts."""
    import re

    used = set(used_metrics)
    # Strip known metric phrase before matching generic exclusions.
    scrubbed = re.sub(r"\bnet sales excluding other income\b", " ", text)

    for match in re.finditer(
        r"\b(?:excluding|without|other than)\s+([a-z0-9 &/-]{2,60})", scrubbed
    ):
        clause = match.group(1)
        for stop in _EXCLUDED_STOPWORDS:
            if stop in clause:
                clause = clause.split(stop, 1)[0]
        clause = clause.strip()
        if not clause:
            continue
        if re.search(r"\bcommercial paper\b", clause):
            if "commercial_paper" in used:
                return "Excluded commercial paper cannot appear in the calculation."
            continue
        if re.search(
            r"\b(?:marketable securities|short[- ]term investments)\b", clause
        ):
            if "current_securities" in used:
                return (
                    "Excluded marketable securities cannot appear in the calculation."
                )
            continue
        if re.search(r"\bleases?\b|\blease liabilities\b", clause):
            if "lease_liabilities" in used:
                return "Excluded lease liabilities cannot appear in the calculation."
            continue
        return f"Requested exclusion ('{clause}') cannot be verified against extracted financial facts."

    if (
        re.search(
            r"\b(?:including|with|plus)\s+(?:current\s+)?(?:marketable securities|short[- ]term investments)\b",
            scrubbed,
        )
        and "current_securities" not in used
    ):
        return "Requested marketable securities are missing from the calculation."
    if (
        re.search(r"\b(?:including|with|plus)\s+commercial paper\b", scrubbed)
        and "commercial_paper" not in used
    ):
        return "Requested commercial paper is missing from the calculation."
    if (
        re.search(
            r"\b(?:including|with|plus)\s+(?:lease liabilities|leases?)\b", scrubbed
        )
        and "lease_liabilities" not in used
    ):
        return "Requested lease liabilities are missing from the calculation."
    return None
