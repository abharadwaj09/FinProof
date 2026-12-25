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

MAX_EXPR_DEPTH = 6
MAX_EXPR_NODES = 15
MAX_EXPR_OPERANDS = 8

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
            "vendor_non_trade_receivables",
            "other_current_assets",
        }
    ),
    "current_liabilities": frozenset(
        {
            "payables",
            "current_debt",
            "commercial_paper",
            "deferred_revenue",
            "other_current_liabilities",
        }
    ),
    "total_assets": frozenset({"current_assets", "noncurrent_assets"}),
    "total_liabilities": frozenset(
        {
            "current_liabilities",
            "noncurrent_liabilities",
            "current_debt",
            "noncurrent_debt",
            "commercial_paper",
        }
    ),
}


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
    args: list[ExprNode | LeafRef] = Field(min_length=2, max_length=MAX_EXPR_OPERANDS)

    @model_validator(mode="after")
    def validate_bounds(self) -> ExprNode:
        stats = {"nodes": 0, "operands": 0}

        def walk(node: ExprNode | LeafRef, depth: int) -> None:
            if depth > MAX_EXPR_DEPTH:
                raise ValueError(f"Expression exceeds max depth {MAX_EXPR_DEPTH}.")
            if isinstance(node, LeafRef):
                stats["operands"] += 1
                if stats["operands"] > MAX_EXPR_OPERANDS:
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
                isinstance(child, ExprNode) for child in node.args
            ):
                raise ValueError(f"Operation '{node.op}' requires direct fact leaves.")
            for child in node.args:
                walk(child, depth + 1)

        walk(self, 1)
        return self


ExprNode.model_rebuild()


def iter_leaves(node: ExprNode | LeafRef) -> list[LeafRef]:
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
