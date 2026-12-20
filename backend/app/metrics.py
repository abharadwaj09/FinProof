import json
import re
from decimal import Decimal
from pathlib import Path


def normalize(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


taxonomy = json.loads(Path(__file__).with_name("metrics.v2.json").read_text())
aliases = {
    (statement, normalize(label)): metric
    for statement, metrics in taxonomy.items()
    for metric, names in metrics.items()
    for label in [metric, *names]
}


def lookup(statement: str, section: str, label: str) -> str | None:
    return aliases.get((statement, normalize(section + " " + label))) or aliases.get(
        (statement, normalize(label))
    )


DASHES = {"—", "–", "-", "−"}


def parse_value(raw: str) -> Decimal | None:
    text = raw.strip().replace("$", "").strip().removesuffix("%").strip()
    if text in DASHES:
        return Decimal(0)
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    text = text.replace("−", "-")
    if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", text):
        return None
    if negative and text.startswith(("+", "-")):
        return None
    return Decimal(("-" if negative else "") + text.replace(",", ""))


def units(caption: str, metric: str | None, raw: str):
    if "%" in raw:
        return "percent", 1
    if metric and metric.startswith("eps_"):
        return "per_share", 1
    count = bool(metric and metric.startswith("shares_"))
    scales = re.findall(r"\b(?:thousands|millions|billions)\b", caption.lower())
    exponent = {"thousands": 3, "millions": 6, "billions": 9}
    if count and "shares" in caption.lower() and len(scales) > 1:
        return "count", 10 ** exponent[scales[1]]
    return ("count" if count else "monetary"), 10 ** exponent[
        scales[0]
    ] if scales else 1
