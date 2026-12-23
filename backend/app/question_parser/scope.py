"""Account for qualifiers left outside recognized metric and statement phrases."""

import re
import unicodedata

from app.metrics import normalize

from .rules import PHRASE, STATEMENT, YEAR

_SUFFIX = re.compile(r" (?:inc|incorporated|corporation|corp|limited|ltd|plc|llc|co)$")
# Closed grammar: unknown modifiers cannot silently collapse to a company total.
_LANGUAGE = frozenset(
    [
        "a",
        "an",
        "the",
        "this",
        "that",
        "its",
        "our",
        "company",
        "firm",
        "consolidated",
        "statement",
        "statements",
        "of",
        "for",
        "from",
        "to",
        "during",
        "and",
        "or",
        "by",
        "as",
        "in",
        "at",
        "on",
        "between",
        "with",
        "against",
        "over",
        "versus",
        "vs",
        "what",
        "which",
        "when",
        "how",
        "much",
        "many",
        "was",
        "were",
        "is",
        "are",
        "has",
        "have",
        "had",
        "did",
        "does",
        "do",
        "can",
        "you",
        "me",
        "please",
        "give",
        "spend",
        "spent",
        "paid",
        "earn",
        "earned",
        "generated",
        "came",
        "attributable",
        "use",
        "using",
        "yoy",
        "show",
        "tell",
        "find",
        "calculate",
        "compute",
        "report",
        "reported",
        "provide",
        "amount",
        "figure",
        "number",
        "value",
        "balance",
        "balances",
        "ending",
        "ended",
        "year",
        "years",
        "fiscal",
        "fy",
        "annual",
        "previous",
        "prior",
        "last",
        "compared",
        "compare",
        "comparison",
        "most",
        "recent",
        "latest",
        "ratio",
        "divided",
        "growth",
        "rate",
        "grew",
        "change",
        "changed",
        "difference",
        "absolute",
        "subtract",
        "minus",
        "margin",
        "cagr",
        "compound",
        "percentage",
        "percent",
        "point",
        "points",
        "increase",
        "increased",
        "decrease",
        "decreased",
        "rise",
        "rose",
        "fell",
        "fall",
        "decline",
        "declined",
        "up",
        "down",
        "usd",
        "dollars",
        "dollar",
        "million",
        "millions",
        "billion",
        "billions",
        "thousand",
        "thousands",
        "positive",
        "negative",
        "sign",
        "signed",
        "total",
        "net",
        "equal",
        "equals",
        "express",
        "expressed",
    ]
)


def normalize_name(name):
    return normalize(unicodedata.normalize("NFKD", name or ""))


def company_names(company):
    full = normalize_name(company)
    base = _SUFFIX.sub("", full)
    names = {name for name in (full, base) if name}
    if len(base.split()) > 1:
        names.add(base.replace(" ", ""))
    return names


def scope_problem(question, company, entity=None):
    names = company_names(company)
    if entity and not names.intersection(company_names(entity)):
        return (
            "The requested company does not match this filing. Select its own report."
        )
    raw = unicodedata.normalize("NFKD", question)
    if any(c.isalpha() and not c.isascii() for c in raw):
        return (
            "I cannot establish the requested company or segment in these statements."
        )
    text = normalize(re.sub(r"['’]s\b", "", raw, flags=re.IGNORECASE))
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(name)}\b", " ", text)
    text = " ".join(text.split())
    rest = PHRASE.sub(" ", STATEMENT.sub(" ", YEAR.sub(" ", text)))
    extra = [word for word in rest.split() if word not in _LANGUAGE]
    if extra:
        return (
            f"I cannot match ‘{' '.join(extra)}’ to the filing company or to a metric "
            "or segment in its primary statements. Select the relevant filing or ask for a reported line item."
        )
    return None
