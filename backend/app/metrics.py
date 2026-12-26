import json
import re
from decimal import Decimal
from pathlib import Path


def normalize(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


taxonomy = json.loads(Path(__file__).with_name("metrics.v2.json").read_text())
# V3 extends the frozen v2 taxonomy used in the human review.
for statement, additions in json.loads(
    Path(__file__).with_name("metrics.v3.json").read_text()
).items():
    taxonomy[statement].update(additions)

for statement, additions in json.loads(
    Path(__file__).with_name("metrics.v4.json").read_text()
).items():
    for metric, names in additions.items():
        taxonomy[statement].setdefault(metric, []).extend(names)

aliases = {
    (statement, normalize(label)): metric
    for statement, metrics in taxonomy.items()
    for metric, names in metrics.items()
    for label in [metric, *names]
}


def lookup(statement: str, section: str, label: str) -> str | None:
    # Par value and share counts qualify the equity line, not the monetary cells.
    if statement == "balance":
        heading, separator, details = label.partition(",")
        if separator and re.search(r"\bpar value\b", details, re.IGNORECASE):
            combined = aliases.get((statement, normalize(heading)))
            if combined == "common_stock_and_additional_paid_in_capital":
                return combined
    return aliases.get((statement, normalize(section + " " + label))) or aliases.get(
        (statement, normalize(label))
    )


DASHES = {"—", "–", "-", "−"}


def parse_value(raw: str) -> Decimal | None:
    text = (
        raw.strip()
        .replace("$", "")
        .replace("\u2005", "")
        .replace("\u2009", "")
        .replace("\u00a0", "")
        .strip()
        .removesuffix("%")
        .strip()
    )
    if text in DASHES:
        return Decimal(0)
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    text = text.replace("−", "-")
    if re.fullmatch(r"[+-]?\d{1,2}(?:,\d{2})+,\d{3}", text):
        text = text.replace(",", "")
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
    if re.search(r"(?:₹|INR)\s*crore\b", caption, re.IGNORECASE):
        return "monetary", 10000000
    count = bool(metric and metric.startswith("shares_"))
    scales = re.findall(r"\b(thousands?|millions?|billions?)\b", caption.lower())
    exponent = {"thousand": 3, "million": 6, "billion": 9}
    if count and "shares" in caption.lower() and len(scales) > 1:
        return "count", 10 ** exponent[scales[1].rstrip("s")]
    return ("count" if count else "monetary"), 10 ** exponent[
        scales[0].rstrip("s")
    ] if scales else 1
