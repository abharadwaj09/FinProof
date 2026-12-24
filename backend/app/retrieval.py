"""Local BM25 plus sparse financial concept vectors. Never generate facts from hits."""

import math
import re
from collections import Counter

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
    return Counter(CONCEPT.get(w, w) for w in tokens)


def rank(query, passages, limit=5):
    """Return indices. Use concept overlap for candidate recall and cosine reranking."""
    words = terms(query)
    q = vector(words)
    if not q or not passages:
        return []
    counts = [Counter(terms(text)) for text in passages]
    n = len(counts)
    mean = sum(d.total() for d in counts) / n or 1
    df = Counter(w for d in counts for w in d)
    weights = {w: math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5)) for w in set(words)}
    scores = []
    for i, d in enumerate(counts):
        norm = 1.2 * (0.25 + 0.75 * d.total() / mean)
        bm = sum(
            weight * 2.2 * d[w] / (norm + d[w])
            for w, weight in weights.items()
            if w in d
        )
        v = vector(d)
        overlap = sum(v[k] for k in q)
        if not overlap:
            continue
        cosine = overlap / math.sqrt(len(v) * len(q))
        scores.append((bm + cosine * sum(weights.values()), i))
    return [i for _, i in sorted(scores, key=lambda pair: -pair[0])[:limit]]
