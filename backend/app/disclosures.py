"""Read headed, year-column subtables inside an explicitly linked note."""

import re
from decimal import Decimal

from pydantic import BaseModel

from .footnotes import HEADING, Footnote, links
from .metrics import normalize, parse_value
from .models import Fact


class Part(BaseModel):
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
        path = []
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
    for note in links(fact.metric_raw, fact.pdf_page_index, pages):
        parts = None
        if note.excerpt and note.pdf_page_index is not None:
            page = pages[note.pdf_page_index]
            start = page.find(note.excerpt)
            if start >= 0:
                end = HEADING.search(page, start + 1)
                parts = reconcile(fact, page[start : end.start() if end else None])
        results.append(Disclosure(**note.model_dump(), breakdown=parts))
    return results
