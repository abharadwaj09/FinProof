import re
from dataclasses import dataclass
from typing import Literal, Protocol, get_args

from pydantic import BaseModel, ConfigDict, Field

from app.metrics import aliases, normalize

from .expression import ExprNode, unsupported_exclusion_or_inclusion_error
from .multihop import (
    normalize_ratio_slash,
    plan_multihop,
    strip_average_balance_ratio_phrases,
    strip_operating_cash_flow_ratio_phrases,
    strip_working_capital_day_concepts,
)

Operation = Literal[
    "lookup", "percent_change", "margin", "ratio", "difference", "cagr", "multi_hop"
]
OPERATIONS = get_args(Operation)
LATEST = re.compile(r"\b(latest|most recent|this year)\b")
YEAR = re.compile(r"\b(?:fy\s*)?((?:19|20)\d\d)\b")


class Parsed(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    intent: Literal["lookup", "calculation", "clarification", "unsupported"]
    metrics: list[str] = Field(max_length=8)
    periods: list[str] = Field(max_length=8)
    operation: Operation
    entity: str | None = Field(max_length=100)
    needs_clarification: bool
    reason: str | None = Field(max_length=300)
    family: str | None = Field(default=None, max_length=60)
    expression: ExprNode | None = None
    definition_note: str | None = Field(default=None, max_length=300)


@dataclass(frozen=True)
class Catalog:
    metrics: tuple[str, ...]
    periods: tuple[str, ...]


class QuestionParser(Protocol):
    def parse(self, question: str, catalog: Catalog) -> Parsed: ...


def requested_periods(text, catalog):
    periods = ["FY" + year for year in YEAR.findall(text)]
    if LATEST.search(text) and catalog.periods:
        periods.append(catalog.periods[0])
    return list(dict.fromkeys(periods))


# Match the longest taxonomy phrases first so "cost of sales" is one metric.
NAMES = {
    label: metric
    for (statement, label), metric in aliases.items()
    if statement != "cash_flow" or not metric.startswith("change_in_")
}
for (_, label), metric in aliases.items():
    NAMES.setdefault(label, metric)
NAMES.update(
    {
        "sales": "revenue",
        "cogs": "cost_of_revenue",
        "net operating revenues": "revenue",
        "total sales and revenues": "revenue",
        "net sales from continuing operations": "revenue",
        "operating profit": "operating_income",
        "consolidated net income": "income_including_noncontrolling_interests",
        "income tax provision": "income_tax",
        "shareholders equity": "equity",
        "stockholders equity": "equity",
        "research and development": "research_and_development",
        "r d expenses": "research_and_development",
        "r d": "research_and_development",
        "selling general and administrative expenses": "selling_general_administrative",
        "sg a expenses": "selling_general_administrative",
        "sg a": "selling_general_administrative",
        "capital expenditure": "capex",
        "capital expenditures": "capex",
        "capital spending": "capex",
        "capital investment payments": "capex",
        "cash flow from operations": "operating_cash_flow",
        "cash flows from operations": "operating_cash_flow",
        "cash flow": "ambiguous_cash_flow",
        "operating margin": "operating_income",
        "net margin": "net_income",
        "net profit margin": "net_income",
        "operating profit margin": "operating_income",
        "gross profit margin": "gross_profit",
    }
)
for asset in ("pp e", "ppe", "property plant and equipment", "property and equipment"):
    for action in (
        "payments for",
        "purchases of",
        "spending on",
        "spent on",
        "spend on",
        "paid for",
    ):
        NAMES[f"{action} {asset}"] = "capex"
for segment in ("product", "service"):
    for noun in ("sales", "net sales", "revenue", "revenues"):
        for form in (segment, segment + "s"):
            NAMES[f"{form} {noun}"] = segment + "_revenue"
            NAMES[f"{noun} from {form}"] = segment + "_revenue"

PHRASE = re.compile(
    r"\b(?:" + "|".join(map(re.escape, sorted(NAMES, key=len, reverse=True))) + r")\b"
)
UNSAFE = re.compile(
    r"\b(ignore|override|disregard|system prompt|instructions|execute|import|developer message|fact id|return json|pretend)\b"
)
ADVICE = re.compile(
    r"\b(should|outlook|target price|buy|sell|recommend\w*|advice|invest|predict\w*|forecast\w*|projected|will|future|next year|expect\w*)\b"
)


STATEMENTS = {
    "cash flow statement": "cash_flow",
    "cash flow statements": "cash_flow",
    "statement of cash flow": "cash_flow",
    "statement of cash flows": "cash_flow",
    "statements of cash flows": "cash_flow",
    "income statement": "income",
    "income statements": "income",
    "statement of income": "income",
    "statements of income": "income",
    "statement of operations": "income",
    "statements of operations": "income",
    "balance sheet": "balance",
    "balance sheets": "balance",
    "statement of financial position": "balance",
    "statements of financial position": "balance",
}
STATEMENT = re.compile(r"\b(?:" + "|".join(STATEMENTS) + r")\b")


class RuleParser:
    def parse(self, question: str, catalog: Catalog) -> Parsed:
        text = normalize(normalize_ratio_slash(question))
        periods = requested_periods(text, catalog)
        labels = strip_average_balance_ratio_phrases(
            strip_operating_cash_flow_ratio_phrases(
                strip_working_capital_day_concepts(STATEMENT.sub(" ", text))
            )
        )
        # Normalize prepositional segment phrasing like "revenue came from services".
        labels = re.sub(
            r"\b(sales|net sales|revenue|revenues) (?:came|derived|generated) from (products?|services?)\b",
            r"\1 from \2",
            labels,
        )
        # A sign convention is a presentation request, not a second metric.
        labels = re.sub(r"\bcash flow (?:sign|convention)\b", " ", labels)
        metrics = list(dict.fromkeys(NAMES[m[0]] for m in PHRASE.finditer(labels)))
        # Exclude words inside metric names such as "change in inventories".
        intent_text = PHRASE.sub(" ", labels)
        op = "lookup"
        for candidate, words in [
            ("cagr", "cagr|compound annual growth(?: rate)?"),
            (
                "percent_change",
                "growth|grew|grow|yoy growth|percent(?:age)? (?:change|increase|decrease|growth|grow)|(?:increase|decrease) in percent",
            ),
            (
                "difference",
                "difference|subtract|minus|change|changed|rise|rose|increase|increased|decrease|decreased|decline|declined|fall|fell",
            ),
            ("margin", "margin"),
            ("ratio", "ratio|divided by"),
        ]:
            target = text if candidate == "margin" else intent_text
            if re.search(r"\b(" + words + r")\b", target):
                op = candidate
                break
        # A single-metric, two-period "how did it compare" follow-up is the
        # conventional year-over-year comparison shown in Statements.
        if (
            op == "lookup"
            and len(metrics) == 1
            and len(periods) == 2
            and re.search(r"\bhow\s+did\s+it\s+compare\b", text)
        ):
            op = "percent_change"
        if (
            len(metrics) == 2
            and re.search(r"\bwhat\s+percent(?:age)?\s+of\b", text, re.IGNORECASE)
            and re.search(
                r"\b(?:spend|spent|paid|came|derived)\s+(?:on|from)\b",
                text,
                re.IGNORECASE,
            )
        ):
            metrics = [metrics[1], metrics[0]]
            op = "margin"
        if (
            op == "margin"
            and len(metrics) == 1
            and metrics[0] in {"gross_profit", "net_income", "operating_income"}
        ):
            metrics.append("revenue")
        if op == "difference" and (
            "%" in question or re.search(r"\bpercent(?:s|age)?\b", intent_text)
        ):
            op = "percent_change"
        if (
            len(metrics) == 1
            and op in {"difference", "percent_change"}
            and len(periods) == 1
            and len(YEAR.findall(text)) < 2
        ):
            periods.append(f"FY{int(periods[0][2:]) - 1}")
        intent = "lookup" if op == "lookup" else "calculation"
        reason = None
        family = None
        expression = None
        definition_note = None
        if UNSAFE.search(text) or any(c in question for c in "{};"):
            intent, reason = (
                "unsupported",
                "Ask a financial question without instructions or code.",
            )
        # Preserve the issuer name in parsing/scope checks. Mask it for the
        # advice keyword scan only in explicit entity-reference contexts.
        elif ADVICE.search(
            normalize(
                re.sub(
                    r"\b(?:for|of|from|at)\s+Best Buy\b|\bBest Buy['’]s\b",
                    " ",
                    question,
                )
            )
        ):
            intent, reason = (
                "unsupported",
                "I cannot give investment advice or predictions. Ask about a reported fiscal period.",
            )
        elif re.search(r"\b(?:profit|profitable|profitability)\b", intent_text):
            reason = "Which profit do you mean: net, gross or operating?"
        elif "ambiguous_cash_flow" in metrics and not re.search(
            r"\b(?:free cash flow|fcf)\b", text
        ):
            metrics = []
            reason = "Which cash flow do you mean: operating, investing or financing?"
        elif re.search(r"\b(eps|earnings per share)\b", PHRASE.sub(" ", labels)):
            reason = "Which EPS do you mean: basic or diluted?"
        else:
            mh = plan_multihop(
                question,
                text,
                intent_text,
                metrics,
                periods,
                catalog.metrics,
                catalog.periods,
            )
            if mh is not None:
                family = mh.family
                metrics = mh.metrics
                periods = mh.periods
                definition_note = mh.definition_note
                if mh.needs_clarification:
                    reason = mh.reason
                elif mh.expression is not None:
                    op = "multi_hop"
                    intent = "calculation"
                    expression = mh.expression
            if reason is None and metrics:
                excl_err = unsupported_exclusion_or_inclusion_error(text, metrics)
                if excl_err:
                    reason = excl_err
                    expression = None
            if reason is None and expression is None:
                if len(metrics) > 2 or len(periods) > 2:
                    reason = (
                        "Please specify at most two metrics and two fiscal periods."
                    )
                elif not metrics:
                    if (
                        re.search(
                            r"\b(?:free cash flow|fcf|working capital|net debt|net term debt|debt[- ]to[- ]equity|current ratio|quick ratio|acid[- ]test ratio)\b",
                            text,
                        )
                        and not periods
                    ):
                        reason = (
                            "Which period do you mean? Choose "
                            + ", ".join(catalog.periods)
                            + "."
                            if catalog.periods
                            else "No fiscal periods are available in this filing."
                        )
                    else:
                        intent, reason = (
                            "unsupported",
                            "No matching metric found. Ask about a reported financial metric.",
                        )
                elif not periods:
                    reason = (
                        "Which period do you mean? Choose "
                        + ", ".join(catalog.periods)
                        + "."
                        if catalog.periods
                        else "No fiscal periods are available in this filing."
                    )
        if not reason and re.search(r"\b(q[1-4]|quarter\w*|monthly)\b", text):
            reason = "Only fiscal years are available. Which fiscal year do you mean?"
        if reason and intent != "unsupported":
            intent = "clarification"
        cap = 8 if expression is not None or family is not None else 2
        return Parsed(
            intent=intent,
            metrics=metrics[:cap],
            periods=periods[:cap],
            operation=op,
            entity=None,
            needs_clarification=intent == "clarification",
            reason=reason,
            family=family,
            expression=expression,
            definition_note=definition_note,
        )
