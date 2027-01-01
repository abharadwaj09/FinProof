"""Account for qualifiers left outside recognized metric and statement phrases."""

import re
import unicodedata

from app.metrics import normalize

from .multihop import (
    MULTIHOP_CONCEPT,
    normalize_ratio_slash,
    strip_average_balance_ratio_phrases,
    strip_operating_cash_flow_ratio_phrases,
    strip_working_capital_day_phrases,
)
from .rules import PHRASE, STATEMENT, YEAR

_SUFFIX = re.compile(
    r"(?: (?:inc|incorporated|corporation|corp|limited|ltd|plc|llc|co|ag|sa|s a|nv|n v|se|gmbh|company))+$"
)
# Verified issuer rename aliases. Keep this registry narrow and sourced; never
# trust a user-supplied "formerly known as" phrase as proof of company identity.
_HISTORICAL_ISSUER_ALIASES = {
    "block": {"square"},
    "square": {"block"},
}

_INSTRUCTION_CLAUSES = (
    re.compile(
        r"\banswer\s+in\s+units\s+of\s+(?:percent(?:s|age)?|usd\s+(?:millions?|billions?|thousands?))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bround\s+(?:(?:your\s+)?answer\s+)?to\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+decimal\s+places?\b",
        re.IGNORECASE,
    ),
)

# Normalize only recognizable instruction phrases, never the trailing source
# or company/segment text. This avoids expanding the global word allow-list.
_EVIDENCE_INSTRUCTIONS = (
    (r"\b(?:calculate|compute) or extract the answer\b", "calculate the answer"),
    (r"\bby relying on the details\b", "using the details"),
    (
        r"\bgive a solution to the question by using\b",
        "give an answer to the question by using",
    ),
    (r"\bplease utilize information\b", "please use information"),
    (
        r"\bbase your judgments on the information provided primarily in\b",
        "use information primarily in",
    ),
    (
        r"\bplease state answer in usd (thousands?|millions?|billions?)\b",
        r"answer in usd \1",
    ),
    (
        (
            r"\byou are an investment banker and your only resource(?: s)? "
            r"to answer the following question is(?: are)?\b"
        ),
        "use",
    ),
    (r"\bclearly displayed in\b", "clearly shown in"),
)


def _normalize_evidence_instructions(text: str) -> str:
    for pattern, replacement in _EVIDENCE_INSTRUCTIONS:
        text = re.sub(pattern, replacement, text)
    return text


_GENERIC_BRAND_PREFIX = frozenset(
    {
        "american",
        "general",
        "united",
        "national",
        "standard",
        "first",
        "global",
        "international",
        "british",
        "royal",
        "pacific",
        "atlantic",
        "northern",
        "southern",
        "western",
        "eastern",
        "central",
        "new",
        "bank",
        "city",
        "state",
        "data",
        "home",
        "best",
        "auto",
        "tech",
        "next",
        "open",
        "blue",
        "gold",
        "star",
        "core",
        "life",
        "care",
        "health",
        "energy",
        "power",
        "food",
    }
)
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
        "through",
        "with",
        "against",
        "over",
        "relative",
        "versus",
        "vs",
        "compare",
        "compared",
        "comparison",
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
        "considering",
        "data",
        "formerly",
        "known",
        "define",
        "defined",
        "round",
        "your",
        "answer",
        "decimal",
        "decimals",
        "place",
        "places",
        "units",
        "unit",
        "percents",
        "percentage",
        "approach",
        "question",
        "asked",
        "assuming",
        "standpoint",
        "perspective",
        "investment",
        "banking",
        "analyst",
        "access",
        "provided",
        "primarily",
        "information",
        "outlined",
        "according",
        "following",
        "abilities",
        "within",
        "shown",
        "details",
        "line",
        "items",
        "based",
        "basing",
        "judgments",
        "clearly",
        "utilizing",
        "position",
        "financial",
        "metric",
        "help",
        "compute",
        "response",
        "respond",
        "want",
        "who",
        "here",
        "income",
        "p",
        "l",
        "spend",
        "spent",
        "paid",
        "earn",
        "earned",
        "generated",
        "came",
        "derived",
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
        "end",
        "ending",
        "ended",
        "year",
        "years",
        "fiscal",
        "fy",
        "annual",
        "previous",
        "prior",
        "preceding",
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
        "grow",
        "grew",
        "continuing",
        "operations",
        "change",
        "changed",
        "difference",
        "absolute",
        "subtract",
        "minus",
        "plus",
        "add",
        "sum",
        "combine",
        "combined",
        "together",
        "average",
        "mean",
        "across",
        "both",
        "each",
        "two",
        "three",
        "four",
        "five",
        "share",
        "margin",
        "cagr",
        "compound",
        "percentage",
        "percent",
        "point",
        "points",
        "pp",
        "bps",
        "basis",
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
        "including",
        "excluding",
        "without",
        "only",
        "alternative",
        "variant",
        "less",
        "component",
        "components",
        "borrowings",
        "leases",
        "lease",
        "prepaid",
        "consecutive",
        "unadjusted",
        "taking",
        "into",
        "account",
    ]
)


def normalize_name(name):
    return normalize(unicodedata.normalize("NFKD", name or ""))


def company_names(company):
    cleaned = re.sub(
        r"^(?:shareowners|stockholders|shareholders|owners)\s+of\s+(?:the\s+)?",
        "",
        company or "",
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"^(?:the|a|an)\s+", "", cleaned.strip(), flags=re.IGNORECASE)
    full = normalize_name(cleaned)
    base = _SUFFIX.sub("", full).strip()
    names = {name for name in (full, base) if name}
    # Also allow "and" <-> "&" equivalence when "&" was normalized to space
    if "&" in cleaned:
        and_variant = normalize_name(cleaned.replace("&", " and "))
        and_base = _SUFFIX.sub("", and_variant).strip()
        for v in (and_variant, and_base):
            if v:
                names.add(v)
    desc_base = re.sub(
        r" (?:technology|technologies|holdings|group)$", "", base
    ).strip()
    if desc_base and desc_base not in _GENERIC_BRAND_PREFIX and len(desc_base) >= 4:
        names.add(desc_base)
    if len(base.split()) > 1:
        names.add(base.replace(" ", ""))
    return names


def leading_brand_alias(company: str) -> str | None:
    """Return a conservative leading-token brand alias only when unambiguous and non-generic."""
    cleaned = re.sub(
        r"^(?:shareowners|stockholders|shareholders|owners)\s+of\s+(?:the\s+)?",
        "",
        company or "",
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"^(?:the|a|an)\s+", "", cleaned.strip(), flags=re.IGNORECASE)
    # Reject conjunction/preposition names like "Johnson & Johnson" or "Bank of America".
    if re.search(r"\s+(?:&|and|of)\s+", cleaned, flags=re.IGNORECASE):
        return None
    full = normalize_name(cleaned)
    base = _SUFFIX.sub("", full).strip()
    words = base.split()
    if len(words) < 2:
        return None
    lead = words[0]
    if (
        len(lead) < 4
        or lead in _GENERIC_BRAND_PREFIX
        or lead in _LANGUAGE
        or lead.isdigit()
    ):
        return None
    return lead


def scope_problem(question, company, entity=None, peer_companies=None):
    names = company_names(company)
    # Accept only the explicitly stated, curated Block/Square rename pair.
    # A bare historical name remains a scope mismatch (see regression test).
    alias_match = re.search(
        r"\b(?P<subject>block|square)(?:['’]s)?\s*"
        r"\(\s*formerly\s+known\s+as\s+(?P<alias>block|square)\s*\)",
        question,
        re.IGNORECASE,
    )
    rename_mentions = re.findall(r"\bformerly\s+known\s+as\b", question, re.IGNORECASE)
    if rename_mentions:
        # Even a fake alias that coincides with a metric or generic grammar
        # word must not disappear during the later metric/scope substitutions.
        if len(rename_mentions) != 1 or not alias_match:
            return "The historical issuer name is not verified for this filing."
        subject = normalize_name(alias_match.group("subject"))
        alias = normalize_name(alias_match.group("alias"))
        if alias not in _HISTORICAL_ISSUER_ALIASES.get(subject, set()) or not (
            subject in names or alias in names
        ):
            return "The historical issuer name is not verified for this filing."
        names.update({subject, alias})
    if entity and not names.intersection(company_names(entity)):
        return (
            "The requested company does not match this filing. Select its own report."
        )
    raw = unicodedata.normalize("NFKD", normalize_ratio_slash(question))
    if any(c.isalpha() and not c.isascii() for c in raw):
        return (
            "I cannot establish the requested company or segment in these statements."
        )
    # Remove recognizable instruction clauses before scope checking. Do not add
    # their words to the global allow-list, where they could hide company names.
    for instruction in _INSTRUCTION_CLAUSES:
        raw = instruction.sub(" ", raw)
    # Keep the historical parenthetical visible to the ordinary scope check.
    # Only the curated pair above extends the accepted issuer names.
    text = normalize(re.sub(r"['’]s\b", "", raw, flags=re.IGNORECASE))
    text = _normalize_evidence_instructions(text)
    text = re.sub(r"^(?:the)\s+", "", text)
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(rf"\b(?:the\s+)?{re.escape(name)}\b", " ", text)
    # Conservative leading-brand fallback (e.g., "Cisco" for "Cisco Systems, Inc.")
    # when unambiguous across any peer authorized documents.
    lead_alias = leading_brand_alias(company)
    if lead_alias and re.search(rf"\b{re.escape(lead_alias)}\b", text):
        peers = [p for p in (peer_companies or ()) if p and p != company]
        colliding = [
            p
            for p in peers
            if lead_alias in company_names(p) or leading_brand_alias(p) == lead_alias
        ]
        if colliding:
            return (
                f"The company reference ‘{lead_alias}’ is ambiguous across selected filings. "
                "Specify the full company name."
            )
        text = re.sub(rf"\b(?:the\s+)?{re.escape(lead_alias)}\b", " ", text)
    text = " ".join(text.split())
    # Resolve "it" only when exactly one earlier financial metric phrase can be
    # its antecedent. Ambiguous or unanchored pronouns remain scope errors.
    metric_mentions = list(PHRASE.finditer(text))
    pronoun_comparison = re.search(r"\bhow\s+did\s+it\s+compare\b", text)
    if (
        pronoun_comparison
        and len(metric_mentions) == 1
        and metric_mentions[0].end() <= pronoun_comparison.start()
    ):
        text = (
            text[: pronoun_comparison.start()]
            + "how did compare"
            + text[pronoun_comparison.end() :]
        )
    normalized_segment = re.sub(
        r"\b(sales|net sales|revenue|revenues) (?:came|derived|generated) from (products?|services?)\b",
        r"\1 from \2",
        text,
    )
    normalized_segment = strip_average_balance_ratio_phrases(
        strip_operating_cash_flow_ratio_phrases(
            strip_working_capital_day_phrases(normalized_segment)
        )
    )
    rest = PHRASE.sub(
        " ",
        MULTIHOP_CONCEPT.sub(
            " ", STATEMENT.sub(" ", YEAR.sub(" ", normalized_segment))
        ),
    )
    extra = [
        word for word in rest.split() if word not in _LANGUAGE and not word.isdigit()
    ]
    if extra:
        return (
            f"I cannot match ‘{' '.join(extra)}’ to the filing company or to a metric "
            "or segment in its primary statements. Select the relevant filing or ask for a reported line item."
        )
    return None
