"""Structured-first lexical BM25 retrieval over persisted DisclosureItem records."""

from __future__ import annotations

import re
from collections import Counter
from math import log
from statistics import mean

from .models import DisclosureItem

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "fy",
        "how",
        "in",
        "is",
        "it",
        "its",
        "many",
        "much",
        "of",
        "on",
        "or",
        "provide",
        "provided",
        "reported",
        "say",
        "that",
        "the",
        "their",
        "this",
        "to",
        "was",
        "were",
        "what",
        "when",
        "which",
        "why",
        "with",
    }
)


def tokenize(text: str) -> list[str]:
    return [
        w
        for w in re.findall(r"[a-z]+|\d+", text.lower())
        if w not in _STOPWORDS and (len(w) > 1 or w.isdigit())
    ]


def _item_searchable_text(item: DisclosureItem) -> str:
    parts = [
        item.note_title or "",
        item.subsection_title or "",
        item.subsection_title or "",
        item.row_label or "",
        item.row_label or "",
        (item.metric_key or "").replace("_", " "),
        item.col_label or "",
        item.period or "",
        item.text or "",
    ]
    return " ".join(p for p in parts if p)


def retrieve_disclosures(
    items: list[DisclosureItem],
    query: str,
    *,
    note_number: str | None = None,
    source_section: str | None = None,
    evidence_types: set[str] | None = None,
    period: str | None = None,
    currency: str | None = None,
    scope: str | None = None,
    limit: int = 8,
) -> list[tuple[DisclosureItem, float]]:
    """Filter strictly by document metadata, then rank with deterministic BM25.

    Retrieval proposes candidate evidence only; independent verification still
    validates source spans, arithmetic, period, currency, and claim grounding.
    """
    filtered = [
        item
        for item in items
        if (note_number is None or item.note_number == note_number)
        and (source_section is None or item.source_section == source_section)
        and (evidence_types is None or item.evidence_type in evidence_types)
        and (period is None or item.period is None or item.period == period)
        and (currency is None or item.currency is None or item.currency == currency)
        and (scope is None or item.scope is None or item.scope == scope)
    ]
    if not filtered:
        return []

    q_tokens = tokenize(query)
    if not q_tokens:
        return [(item, 0.0) for item in filtered[:limit]]
    q_terms = set(q_tokens)

    docs_tokens = [Counter(tokenize(_item_searchable_text(item))) for item in filtered]
    avg_len = max(1.0, mean([c.total() for c in docs_tokens] or [1.0]))
    n_docs = len(filtered)
    df = Counter(w for c in docs_tokens for w in c)
    idf = {
        w: log(1.0 + (n_docs - count + 0.5) / (count + 0.5)) for w, count in df.items()
    }

    note_hint = None
    if m := re.search(r"\bnote\s+(\d+(?:\.\d+){0,2})\b", query, re.IGNORECASE):
        note_hint = m.group(1)
    q_years = set(re.findall(r"(?:fy\s*)?(20\d\d)", query, re.IGNORECASE))

    scored: list[tuple[DisclosureItem, float]] = []
    for item, counts in zip(filtered, docs_tokens, strict=True):
        doc_len = max(1, counts.total())
        norm = 1.5 * (0.25 + 0.75 * doc_len / avg_len)
        score = sum(
            idf[w] * counts[w] * 2.5 / (counts[w] + norm)
            for w in q_terms
            if w in idf and counts[w] > 0
        )
        if score <= 0:
            continue
        if note_hint and item.note_number == note_hint:
            score += 3.0
        if item.period and any(yr in item.period for yr in q_years):
            score += 1.5
        if item.subsection_title:
            sub_toks = set(tokenize(item.subsection_title))
            if sub_toks & q_terms:
                score += 1.5 * len(sub_toks & q_terms)
        scored.append((item, round(score, 6)))

    scored.sort(
        key=lambda pair: (-pair[1], pair[0].pdf_page_index, pair[0].disclosure_id)
    )
    return scored[:limit]


import math

GROUPS = (
    "revenue revenues sales turnover",
    "income earnings profits profit",
    "inventory inventories stockpiles",
    "litigation lawsuits proceedings legal contingencies",
    "restated restatement restatements revisions revised correction corrections",
    "regulatory regulation regulators compliance regulations",
    "depreciation amortization",
    "increase increased growth grew rise",
    "decrease decreased decline fell",
    "debt borrowings loans borrowing",
    "acquisitions acquisition merger mergers",
    "expenses costs spending expenditures",
    "cash liquidity",
    "tax taxes taxation",
    "impairment impairments writedown",
    "obligations liabilities",
    "risks risk uncertainties",
    "repurchases buybacks",
)
CONCEPT = {word: i for i, group in enumerate(GROUPS) for word in group.split()}
STOP = {
    "the",
    "a",
    "an",
    "on",
    "of",
    "at",
    "for",
    "in",
    "to",
    "from",
    "is",
    "was",
    "were",
    "and",
    "as",
    "it",
    "by",
    "how",
    "what",
    "did",
    "with",
    "this",
    "that",
    "are",
    "which",
    "about",
}


def terms(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def vector(tokens):
    return {CONCEPT.get(w, w) for w in tokens}


_TOPIC_PHRASE_ALIASES = {
    "revenue recognition": (
        r"\brevenue\s+recognition\b",
        r"\brecognition\s+of\s+revenue\b",
        r"\brecogniz(?:e|es|ed|ing)\s+revenue\b",
        r"\brecognis(?:e|es|ed|ing)\s+revenue\b",
        r"\brevenue\s+is\s+recogniz\w*\b",
        r"\brevenue\s+is\s+recognis\w*\b",
    ),
}


def _required_topic_aliases(query: str) -> tuple[str, ...]:
    normalized = " ".join(re.findall(r"[a-z0-9]+", query.lower()))
    for aliases in _TOPIC_PHRASE_ALIASES.values():
        if any(re.search(alias, normalized) for alias in aliases):
            return aliases
    return ()


def rank(query, passages, limit=5, headings=None):
    """Return relevant passage indices using BM25, concept overlap and phrase/heading reranking."""
    words = terms(query)
    q = vector(words)
    if not q or not passages:
        return []
    if headings is None:
        headings = [None] * len(passages)
    if len(headings) != len(passages):
        raise ValueError("headings must align one-to-one with passages")

    required_aliases = _required_topic_aliases(query)
    counts = [Counter(terms(text)) for text in passages]
    n = len(counts)
    mean = sum(d.total() for d in counts) / n or 1
    df = Counter(w for d in counts for w in d)
    weights = {
        w: math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
        for w in set(words)
    }
    query_phrases = [
        " ".join(words[index : index + 2])
        for index in range(len(words) - 1)
    ]
    scores = []
    for i, d in enumerate(counts):
        heading = headings[i] or ""
        searchable = f"{heading} {passages[i]}"
        if required_aliases and not any(
            re.search(alias, searchable, re.IGNORECASE)
            for alias in required_aliases
        ):
            continue
        norm = 1.2 * (0.25 + 0.75 * d.total() / mean)
        bm = sum(
            weight * 2.2 * d[w] / (norm + d[w])
            for w, weight in weights.items()
            if w in d
        )
        v = vector(d)
        overlap = len(v & q)
        heading_terms = vector(terms(heading))
        heading_overlap = len(heading_terms & q)
        phrase_text = " ".join(terms(searchable))
        phrase_bonus = sum(
            2.5 for phrase in query_phrases if phrase and phrase in phrase_text
        )
        if not overlap and not heading_overlap and not phrase_bonus:
            continue
        cosine = overlap / math.sqrt(len(v) * len(q)) if overlap and v else 0.0
        score = (
            bm
            + cosine * sum(weights.values())
            + heading_overlap * 2.0
            + phrase_bonus
        )
        scores.append((score, i))
    return [i for _, i in sorted(scores, key=lambda pair: (-pair[0], pair[1]))[:limit]]
