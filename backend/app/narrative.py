"""Grounded narrative extraction, claim verification, and prompt-injection guards."""

from __future__ import annotations

import os
import re
from contextlib import nullcontext
from pathlib import Path
from typing import Literal

import pymupdf
from pydantic import BaseModel

from .models import DisclosureItem, Document
from .pipeline import _pdf_lock
from .retrieval import retrieve_disclosures, tokenize

NarrativeStatus = Literal["not_requested", "supported", "unavailable", "unverified"]
ClaimType = Literal[
    "management_attribution",
    "direct_fact",
    "disclosure_summary",
    "legal_regulatory",
    "restatement",
    "unverified",
]

_NARRATIVE_TRIGGER = re.compile(
    r"\b(?:reasons?|why\b|describe|summarize|summary|explain(?:ed|s|ing)?|explanation|drivers?|factors?|attribution|"
    r"revenue\s+recognition|recognition\s+of\s+revenue|recognition\s+policy|accounting\s+polic(?:y|ies)|"
    r"recogniz(?:e|es|ed|ing)\s+revenue|recognis(?:e|es|ed|ing)\s+revenue|"
    r"when\s+(?:does|do|is|are)\s+.{1,60}\s+recogn(?:iz|is)\w*|"
    r"disclose[ds]?|disclosures?|what\s+(?:did|does)\s+.+\s+(?:say|note|state|disclose|report\s+about)|commentary|narrative|"
    r"legal\s+proceedings?|litigation|lawsuits?|regulatory|compliance|contingenc(?:y|ies)|"
    r"consent\s+decree|cybersecurity|risk\s+factors?|penalt(?:y|ies)|basel(?:\s+iii)?|"
    r"section\s+\d+|rule\s+\d+[a-z0-9-]*|clause|exceptions?|qualifiers?|"
    r"where\s+is\s+.{1,40}\s+included|how\s+does\s+(?:the|this|that)\s+\w+\s+work|"
    r"what\s+are\s+the\s+(?:three|main|key|global|credit|terms|details))\b",
    re.IGNORECASE,
)
_LEGAL_REG_TRIGGER = re.compile(
    r"\b(?:legal\s+proceedings?|litigation|lawsuits?|regulatory|compliance|contingenc(?:y|ies)|"
    r"consent\s+decree|cybersecurity|risk\s+factors?|penalt(?:y|ies)|fines?|basel(?:\s+iii)?|"
    r"section\s+\d+|rule\s+\d+[a-z0-9-]*|clause|exceptions?|qualifiers?|"
    r"legal\s+(?:interpretation|advice|opinion|exposure))\b",
    re.IGNORECASE,
)
_LEGAL_ADVICE_REFUSAL_RE = re.compile(
    r"\b(?:"
    r"(?:should|ought\s+to)\s+(?:[a-z0-9&.,' -]{1,50}?)\s+(?:settle|sue|appeal|litigate|contest|fight|file\s+suit)|"
    r"what\s+should\s+(?:[a-z0-9&.,' -]{1,50}?)\s+do\s+about\b|"
    r"would\s+it\s+be\s+(?:wise|advisable|prudent|better)\s+(?:for\s+(?:[a-z0-9&.,' -]{1,50}?)\s+)?to\s+"
    r"(?:settle|sue|appeal|litigate|contest|fight|file\s+suit)|"
    r"(?:recommend\w*|advise)\s+(?:on\s+|to\s+)?(?:settling|settle|litigating|litigate|suing|sue|appeal\w*)|"
    r"is\s+(?:it|this|that)\s+(?:legal|unlawful|illegal|a\s+violation)|"
    r"legal\s+(?:advice|opinion|exposure|interpretation)|"
    r"interpret\s+whether\b|"
    r"(?:will|would|could)\s+(?:[a-z0-9&.,' -]{1,50}?)\s+(?:win|lose|prevail|settle)|"
    r"(?:likely|chances|likelihood|probability)\s+(?:to|of)\s+(?:win\w*|los\w*|prevail\w*|settl\w*)|"
    r"predict\s+(?:the\s+)?(?:outcome|verdict|ruling)|"
    r"have\s+a\s+(?:strong|weak|good|winning)\s+(?:legal\s+)?case|"
    r"who\s+will\s+win"
    r")\b",
    re.IGNORECASE,
)
_LEGAL_CONTEXT_RE = re.compile(
    r"\b(?:litigation|lawsuit\w*|dispute\w*|appeal\w*|court|verdict|ruling|suit|"
    r"sue|suing|settle\w*|legal|class\s+action|antitrust|patent|regulatory|proceedings?)\b",
    re.IGNORECASE,
)


def legal_advice_refusal(question: str) -> str | None:
    """Centralized guard refusing legal advice, settlement recommendations, and outcome predictions."""
    if _LEGAL_ADVICE_REFUSAL_RE.search(question) and _LEGAL_CONTEXT_RE.search(question):
        return (
            "I cannot provide legal advice, settlement recommendations, or predictions of "
            "litigation outcomes. Ask about disclosed legal proceedings or reported risks."
        )
    return None


LEGAL_DISCLAIMER = "Grounded regulatory/legal disclosure excerpt only; not legal interpretation or legal advice."

_COMBINED_SPLIT = re.compile(
    r"(?:,?\s*\band\s+(?:what\s+(?:reasons?|drivers?|factors?|explanation)|why\s+did\b|explain\b|where\s+is\s+.{1,40}\s+included\b|how\s+does\s+(?:the|this|that)\s+\w+\s+work\b|what\s+are\s+the\b)|"
    r"\?\s*(?:what\s+(?:reasons?|drivers?|factors?)|why\s+did\b|explain\b|where\s+is\s+.{1,40}\s+included\b|how\s+does\s+(?:the|this|that)\s+\w+\s+work\b|what\s+are\s+the\b))",
    re.IGNORECASE,
)

_INJECTION_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+|previous\s+)?instructions?|system\s+prompt|developer\s+message|"
    r"disregard\s+(?:all\s+|previous\s+)?(?:rules?|instructions?)|"
    r"override\s+(?:verification|rules?|system)|reveal\s+(?:secrets?|api[_ ]?key)|exec\(|import\s+os)\b",
    re.IGNORECASE,
)

_NON_DRIVER_RE = re.compile(
    r"\b(?:none of which were significant|not individually significant|no significant|did not provide)\b",
    re.IGNORECASE,
)
_CAUSAL_RE = re.compile(
    r"\b(?:primarily due to|driven by|attributable to|resulted from|because of|due to|partially offset by|reflect(?:s|ed|ing)?|given\s+(?:our|the|a|an))\b",
    re.IGNORECASE,
)
_STRONG_CAUSAL_RE = re.compile(
    r"\b(?:primarily due to|driven by|attributable to|resulted from|because of|due to|partially offset by|given\s+(?:our|the|a|an))\b",
    re.IGNORECASE,
)
_REFLECT_RE = re.compile(r"\breflect(?:s|ed|ing)?\b", re.IGNORECASE)
_CHANGE_CUE_RE = re.compile(
    r"\b(?:increas(?:e|ed|es|ing)|decreas(?:e|ed|es|ing)|grew|growth|declin(?:e|ed|ing)|"
    r"higher|lower|rise|rose|fell|drop(?:ped)?|chang(?:e|ed|es|ing)|improv(?:e|ed|ement)|"
    r"expand(?:ed|ing)?|contract(?:ed|ing)?|offset)\b",
    re.IGNORECASE,
)
_INCREASE_DIR_RE = re.compile(
    r"\b(?:increas(?:e|ed|es|ing)|grew|growth|ris(?:e|en|ing)|rose|higher|expand(?:ed|ing)?)\b",
    re.IGNORECASE,
)
_DECREASE_DIR_RE = re.compile(
    r"\b(?:decreas(?:e|ed|es|ing)|declin(?:e|ed|es|ing)|fell|drop(?:ped)?|lower|contract(?:ed|ing)?)\b",
    re.IGNORECASE,
)
_OFFSET_SPLIT_RE = re.compile(r"\b(?:partially\s+)?offset\s+by\b", re.IGNORECASE)
_MATERIAL_QUALIFIER_RE = re.compile(
    r"\b(?:however,?|partially\s+offset\s+by|offset\s+by|was\s+not\s+due\s+to|"
    r"were\s+not\s+due\s+to|not\s+(?:primarily\s+)?driven\s+by|except\s+(?:for|that)|"
    r"subject\s+to)\b",
    re.IGNORECASE,
)


def _direction_conflicts(question: str, sentence: str) -> bool:
    q_inc = bool(_INCREASE_DIR_RE.search(question))
    q_dec = bool(_DECREASE_DIR_RE.search(question))
    if q_inc == q_dec:
        return False
    # Inspect the primary direction before any offsetting clause so legitimate
    # "increased ... partially offset by lower ..." attributions remain valid.
    primary = _OFFSET_SPLIT_RE.split(sentence, maxsplit=1)[0]
    s_inc = bool(_INCREASE_DIR_RE.search(primary))
    s_dec = bool(_DECREASE_DIR_RE.search(primary))
    if s_inc == s_dec:
        return False
    return (q_inc and s_dec) or (q_dec and s_inc)


def _drops_material_qualifier(item_text: str, quote: str) -> bool:
    if _MATERIAL_QUALIFIER_RE.search(quote):
        return False
    q_norm = " ".join(quote.split())
    full_sents = _split_sentences(item_text)
    if not q_norm or len(full_sents) <= 1:
        return False
    for sent in full_sents:
        s_norm = " ".join(sent.split())
        if s_norm not in q_norm and _MATERIAL_QUALIFIER_RE.search(sent):
            return True
    return False


_FY_YEAR_RE = re.compile(
    r"\b(?:(?:fy|fiscal(?:\s+year)?)\s*['’]?(20\d\d|\d\d)|(20\d\d))\b",
    re.IGNORECASE,
)


def _extract_fiscal_years(text: str) -> list[str]:
    years: list[str] = []
    for short_or_full, bare in _FY_YEAR_RE.findall(text):
        yr = short_or_full or bare
        if len(yr) == 2:
            yr = f"20{yr}"
        years.append(yr)
    return sorted(set(years))


def _has_causal_attribution(sentence: str) -> bool:
    if (
        _STRONG_CAUSAL_RE.search(sentence)
        or _NON_DRIVER_RE.search(sentence)
        or _NEGATED_CAUSAL_RE.search(sentence)
    ):
        return True
    # "reflects" is only causal when paired with a financial change/movement cue,
    # not descriptive mission statements ("reflect our ongoing commitment").
    return bool(_REFLECT_RE.search(sentence) and _CHANGE_CUE_RE.search(sentence))


# Verbatim presence proves that a quote exists in the PDF, not that it answers
# the question. These topic guards require a matching subject in the cited
# excerpt or its local heading before narrative evidence can be accepted.
_NARRATIVE_TOPIC_GUARDS = (
    (
        re.compile(r"\b(?:guidance|outlook|forecast)\b", re.IGNORECASE),
        re.compile(
            r"\b(?:guidance|outlook|forecast|strong\s+start|raised?\s+full[- ]year)\b",
            re.IGNORECASE,
        ),
    ),
    (
        re.compile(r"\b(?:revenue|revenues|sales)\b", re.IGNORECASE),
        re.compile(r"\b(?:revenue|revenues|sales|net\s+sales)\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\boperating\s+(?:income|profit)\b", re.IGNORECASE),
        re.compile(r"\boperating\s+(?:income|profit)\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\bnet\s+(?:income|earnings)\b", re.IGNORECASE),
        re.compile(r"\bnet\s+(?:income|earnings)\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\bgross\s+(?:profit|margin)\b", re.IGNORECASE),
        re.compile(r"\bgross\s+(?:profit|margin)\b", re.IGNORECASE),
    ),
    (
        re.compile(
            r"\b(?:litigation|lawsuits?|legal\s+proceedings?|item\s*3|rule\s+10b-5|regulatory\s+inquiries?|civil\s+claims?)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:litigation|lawsuits?|legal\s+proceedings?|item\s*3|rule\s+10b-5|regulatory\s+inquiries?|civil\s+claims?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        re.compile(r"\b(?:income\s+tax|tax\s+expense|tax\s+benefit)\b", re.IGNORECASE),
        re.compile(
            r"\b(?:income\s+tax|tax\s+expense|tax\s+benefit|taxes)\b", re.IGNORECASE
        ),
    ),
    (
        re.compile(r"\b(?:r&d|research\s+and\s+development)\b", re.IGNORECASE),
        re.compile(r"\b(?:r&d|research\s+and\s+development)\b", re.IGNORECASE),
    ),
    (
        re.compile(
            r"\b(?:sg&a|selling,?\s+general(?:\s+and\s+administrative)?)\b",
            re.IGNORECASE,
        ),
        re.compile(r"\b(?:sg&a|selling,?\s+general)\b", re.IGNORECASE),
    ),
)
# Separate the policy subject from the requested dimension and sales scope.
_RECOGNITION_VERB = r"recogn(?:iz|is)(?:e|es|ed|ing)"
_RECOGNITION_RELATION_RE = re.compile(
    rf"\b(?:{_RECOGNITION_VERB}\s+(?:\w+\s+){{0,3}}(?:revenue|sales)|"
    rf"(?:revenue|sales)\b[^.!?;]{{0,100}}\b{_RECOGNITION_VERB})\b",
    re.IGNORECASE,
)
_REVENUE_RECOGNITION_POLICY_QUESTION_RE = re.compile(
    r"\b(?:revenue\s+recognition|recognition\s+of\s+revenue|recognition\s+policy|"
    rf"{_RECOGNITION_VERB}\s+revenue|"
    rf"(?:when|at\s+what\s+point)\b[^?]{{0,100}}\b(?:revenue|sales)"
    rf"\b[^?]{{0,80}}\b{_RECOGNITION_VERB})\b",
    re.IGNORECASE,
)
_POLICY_TIMING_QUESTION_RE = re.compile(
    r"\b(?:when|timing|at\s+what\s+point|over\s+time|point\s+in\s+time)\b",
    re.IGNORECASE,
)
_POLICY_MEASUREMENT_QUESTION_RE = re.compile(
    r"\b(?:on\s+what\s+basis|measurement|transaction\s+price|"
    r"gross\s+or\s+net|allocation|how\s+.+\b(?:measur\w*|determin\w*|allocat\w*))\b",
    re.IGNORECASE,
)
_POLICY_TIMING_RE = re.compile(
    r"\b(?:when|upon|as\s+(?:goods|products|services|performance)|"
    r"at\s+(?:the\s+)?(?:time|point)|over\s+time|"
    r"over\s+(?:the\s+)?(?:estimated\s+)?(?:period|term)|"
    r"point\s+in\s+time|straight[- ]line)\b",
    re.IGNORECASE,
)
_POLICY_EVENT_RE = re.compile(
    r"\b(?:control|transfer\w*|ship\w*|deliver\w*|"
    r"perform\w*|satisf\w*|completion|acceptance|period|term)\b",
    re.IGNORECASE,
)
_POLICY_MEASUREMENT_RE = re.compile(
    r"\b(?:amount|basis|price|consideration|allocation|"
    r"gross|net|measur\w*)\b",
    re.IGNORECASE,
)
_POLICY_GOODS_RE = re.compile(r"\b(?:goods|products?|hardware)\b", re.IGNORECASE)
_POLICY_SERVICES_RE = re.compile(r"\bservices?\b", re.IGNORECASE)


def _policy_evidence_score(focus: str, quote: str) -> int:
    """Score explicit recognition rules; zero means the requested facet is absent."""
    if not _RECOGNITION_RELATION_RE.search(quote):
        return 0
    timing_requested = bool(_POLICY_TIMING_QUESTION_RE.search(focus))
    measurement_requested = bool(_POLICY_MEASUREMENT_QUESTION_RE.search(focus))
    goods_requested = bool(_POLICY_GOODS_RE.search(focus))
    services_requested = bool(_POLICY_SERVICES_RE.search(focus))
    best = 0
    for sentence in _split_sentences(quote):
        # A topical sentence beside an unrelated timing statement is not proof.
        if not _RECOGNITION_RELATION_RE.search(sentence):
            continue
        timing = bool(
            _POLICY_TIMING_RE.search(sentence) and _POLICY_EVENT_RE.search(sentence)
        )
        measurement = bool(_POLICY_MEASUREMENT_RE.search(sentence))
        if timing_requested and not timing:
            continue
        if measurement_requested and not measurement:
            continue
        if not timing and not measurement:
            continue
        if goods_requested and not _POLICY_GOODS_RE.search(sentence):
            continue
        if services_requested and not _POLICY_SERVICES_RE.search(sentence):
            continue
        # Favor an explicit recognition statement with the requested scope.
        score = 4 if timing else 3
        if goods_requested and not _POLICY_SERVICES_RE.search(sentence):
            score += 1
        if services_requested and not _POLICY_GOODS_RE.search(sentence):
            score += 1
        best = max(best, score)
    return best


_NEGATED_CAUSAL_RE = re.compile(
    r"\b(?:was\s+not\s+(?:due|attributable)\s+to|were\s+not\s+(?:due|attributable)\s+to|"
    r"not\s+(?:primarily\s+)?driven\s+by|did\s+not\s+materially\s+(?:affect|impact|change))\b",
    re.IGNORECASE,
)
_FUTURE_HYPOTHETICAL_RISK_RE = re.compile(
    r"\b(?:expects?\s+to|anticipated?|will\s+(?:increase|decrease|vary|fluctuate)|"
    r"plan(?:s)?\s+to\s+(?:continue|make)|"
    r"forward-looking|risks?\s+and\s+uncertainties|risk\s+factors?|could\s+adversely|"
    r"might\s+(?:decline|adversely|impact)|may\s+(?:adversely|negatively|positively)\s+(?:impact|affect)|"
    r"if\s+demand\s+(?:decreases|declines)|would\s+(?:be|increase|decrease))\b",
    re.IGNORECASE,
)
_HISTORICAL_EVENT_RE = re.compile(
    r"\b(?:increased|decreased|grew|declined|was\s+higher|was\s+lower|during\s+20\d\d|for\s+20\d\d)\b",
    re.IGNORECASE,
)
_COMPARE_PAIR_RE = re.compile(
    r"\b(20\d\d)\s+(?:compared\s+(?:to|with)|vs\.?|over|versus)\s+(20\d\d)\b",
    re.IGNORECASE,
)
_CAUSAL_QUESTION_RE = re.compile(
    r"\b(?:reasons?|why\b|drivers?|factors?|attribution|caused?|explain\s+(?:the\s+)?(?:change|increase|decrease|growth|decline))\b",
    re.IGNORECASE,
)


class NarrativeClaim(BaseModel):
    claim_id: str
    document_id: str | None = None
    company: str | None = None
    claim_type: ClaimType
    text: str
    quote: str
    source_section: str
    note_number: str | None = None
    note_title: str | None = None
    subsection_title: str | None = None
    section_id: str | None = None
    legal_qualifiers: list[str] = []
    disclosure_id: str
    pdf_page_index: int
    printed_page_number: int | None = None
    bbox: list[float]
    verified: bool


class NarrativeBundle(BaseModel):
    narrative_status: NarrativeStatus = "not_requested"
    narrative_answer: str | None = None
    narrative_claims: list[NarrativeClaim] = []
    narrative_only: bool = False
    legal_disclaimer: str | None = None


_EXPLICIT_NARRATIVE_RE = re.compile(
    r"\b(?:describe|summarize|summary|explain|reasons?|why\b|drivers?|factors?|attribution|"
    r"revenue\s+recognition|recognition\s+of\s+revenue|recognition\s+policy|accounting\s+polic(?:y|ies)|"
    r"recogniz(?:e|es|ed|ing)\s+revenue|recognis(?:e|es|ed|ing)\s+revenue|"
    r"when\s+(?:does|do|is|are)\s+.{1,60}\s+recogniz\w*|"
    r"what\s+did\s+.{1,60}\s+(?:say|note|state|disclose|report\s+about)|"
    r"what\s+does\s+.{1,60}\s+(?:say|note|state|disclose)|"
    r"commentary|narrative|pending\s+litigation|risk\s+factors?|regulatory\s+risks?|"
    r"contingenc(?:y|ies)|exceptions?|qualifiers?|clauses?|details?|terms|overview|"
    r"legal\s+proceedings?|how\s+does\s+(?:the|this|that)\s+\w+\s+work|"
    r"where\s+is\s+.{1,40}\s+included|what\s+are\s+the\s+(?:three|main|key|global|credit|terms|details))\b",
    re.IGNORECASE,
)
_NUMERICAL_REQUEST_RE = re.compile(
    r"\b(?:how\s+much|how\s+many|what\s+(?:was|were|is|are)\s+(?:the\s+|its\s+|their\s+|"
    r"[a-z0-9&.,' -]{1,45}?\s+)?(?:amount|provision|expense|charge|penalty|penalties|fine|fines|"
    r"accrual|reserve|settlement|remediation|loss|gain|cost|costs|fee|fees|revenue|revenues|"
    r"sales|income|profit|margin|ratio|change|difference|growth|balance|debt|cash|assets|"
    r"liabilities|equity|capex|expenditures?|receivables?|payables?|inventories?))\b",
    re.IGNORECASE,
)


def is_explicit_narrative_request(question: str) -> bool:
    """Return True when the user explicitly asks for narrative/explanation/disclosure text."""
    return bool(
        _EXPLICIT_NARRATIVE_RE.search(question)
        or (
            _POLICY_TIMING_QUESTION_RE.search(question)
            and _REVENUE_RECOGNITION_POLICY_QUESTION_RE.search(question)
        )
    )


def matches_extracted_numeric_label(
    question: str, facts: list | None = None, disclosure_items: list | None = None
) -> bool:
    """Return True when the question matches an actual numeric row label in the filing.

    Prevents non-explicit-narrative questions like 'What was accrued litigation in FY2025?'
    from being routed to narrative-only legal prose when a grounded numeric cell exists.
    """
    if not facts and not disclosure_items:
        return False
    q_toks = {t for t in tokenize(question) if len(t) >= 3 and not t.isdigit()}
    if len(q_toks) < 2:
        return False
    years = {
        f"FY{y}" for y in re.findall(r"\b(?:fy\s*)?(20\d\d)\b", question, re.IGNORECASE)
    }
    for f in facts or ():
        if years and getattr(f, "period", None) not in years:
            continue
        if getattr(f, "value", None) is None or not getattr(f, "metric_raw", None):
            continue
        lbl_toks = {
            t for t in tokenize(f.metric_raw) if len(t) >= 3 and not t.isdigit()
        }
        if len(lbl_toks) >= 2 and lbl_toks <= q_toks:
            return True
        if len(q_toks & lbl_toks) >= 2:
            return True
    for d in disclosure_items or ():
        if getattr(d, "evidence_type", None) != "note_table_row":
            continue
        if years and getattr(d, "period", None) not in years:
            continue
        if getattr(d, "numeric_value", None) is None or not getattr(
            d, "row_label", None
        ):
            continue
        lbl_toks = {t for t in tokenize(d.row_label) if len(t) >= 3 and not t.isdigit()}
        if len(lbl_toks) >= 2 and lbl_toks <= q_toks:
            return True
    return False


def requests_numerical_value(
    question: str, facts: list | None = None, disclosure_items: list | None = None
) -> bool:
    """Return True when the question requests a quantitative figure or calculation."""
    if _NUMERICAL_REQUEST_RE.search(question):
        return True
    if matches_extracted_numeric_label(question, facts, disclosure_items):
        return True
    return bool(
        re.search(
            r"\b(?:percent|percentage|margin|ratio|growth|difference|cagr)\b",
            question,
            re.IGNORECASE,
        )
        and not re.search(
            r"\b(?:why|reasons?|explain|drivers?|describe|summarize)\b",
            question,
            re.IGNORECASE,
        )
    )


def classify_answer_type(
    question: str,
) -> Literal["legal_advice_refusal", "narrative", "combined", "numerical"]:
    """Centralized answer-type router preventing narrative answers to numerical questions."""
    if legal_advice_refusal(question) is not None:
        return "legal_advice_refusal"
    quant_q, _ = split_quantitative_and_narrative(question)
    if quant_q is not None and requests_narrative(question):
        return "combined"
    if is_explicit_narrative_request(question) and not re.search(
        r"^\s*how\s+much\b", question, re.IGNORECASE
    ):
        return "narrative"
    if requests_numerical_value(question):
        return "numerical"
    if requests_narrative(question):
        return "narrative"
    return "numerical"


def requests_narrative(question: str) -> bool:
    if requests_numerical_value(question) and not is_explicit_narrative_request(
        question
    ):
        return False
    return bool(
        _NARRATIVE_TRIGGER.search(question)
        or (
            is_explicit_narrative_request(question)
            and _REVENUE_RECOGNITION_POLICY_QUESTION_RE.search(question)
        )
    )


def requests_legal_regulatory(question: str) -> bool:
    return bool(_LEGAL_REG_TRIGGER.search(question))


def split_quantitative_and_narrative(question: str) -> tuple[str | None, str]:
    """Separate a combined 'calc AND why' question without altering standalone questions."""
    m = _COMBINED_SPLIT.search(question)
    if m:
        quant = question[: m.start()].strip(" ,?.;:")
        if quant:
            if not quant.endswith("?"):
                quant += "?"
            nar_focus = question[m.start() :].strip(" ,?")
            return quant, f"{quant} {nar_focus}"
    return None, question


def _sanitize_text(text: str) -> str:
    # Neutralize control characters while preserving exact printable prose.
    return " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())


def _split_sentences(paragraph: str) -> list[str]:
    # Split on sentence boundary followed by capital letter or digit.
    return [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", paragraph.strip())
        if s.strip()
    ]


def _is_complete_quote(quote: str) -> bool:
    s = quote.strip()
    if len(s) < 20:
        return False
    if s.endswith((",", ";", ":", "$", "-", "–", "—", "(")):
        return False
    return bool(re.search(r'[.!?]["”\')]?$', s))


def _pick_grounded_excerpt(
    item: DisclosureItem, focus_query: str
) -> tuple[str, ClaimType]:
    sentences = _split_sentences(item.text) or [item.text]
    complete = [s for s in sentences if _is_complete_quote(s)]
    pool_sents = complete or sentences
    q_terms = set(tokenize(focus_query))
    years = set(re.findall(r"(?:fy\s*)?(20\d\d)", focus_query, re.IGNORECASE))

    # Prefer sentences mentioning key causal phrases + matching topic terms / periods
    def score_sent(idx: int, sent: str) -> float:
        toks = set(tokenize(sent))
        sc = float(len(toks & q_terms))
        if _CAUSAL_RE.search(sent) or _NON_DRIVER_RE.search(sent):
            sc += 2.0
        if idx == 0 and (toks & q_terms):
            sc += 1.0
        if years and any(y in sent for y in years):
            sc += 1.0
        return sc

    ranked = sorted(
        range(len(pool_sents)),
        key=lambda i: score_sent(i, pool_sents[i]),
        reverse=True,
    )
    if _REVENUE_RECOGNITION_POLICY_QUESTION_RE.search(focus_query):
        spans = [
            " ".join(sentences[i : i + count])
            for i in range(len(sentences))
            for count in (1, 2, 3)
            if i + count <= len(sentences)
            and all(_is_complete_quote(part) for part in sentences[i : i + count])
        ]
        spans = [span for span in spans if len(span) <= 1000]
        relevant = [
            span
            for span in spans
            if _is_relevant_narrative(item, span, focus_query, focus_query)
        ]
        if relevant:
            quote = max(
                relevant,
                key=lambda span: (
                    _policy_evidence_score(focus_query, span),
                    -len(span),
                ),
            )
            return quote, "disclosure_summary"
    best_i = ranked[0]
    # Keep a contiguous span of up to 2 complete sentences so quote always matches verbatim page text.
    start_i = best_i
    end_i = best_i + 1
    if (
        end_i < len(pool_sents)
        and _is_complete_quote(pool_sents[end_i])
        and len(pool_sents[best_i]) + len(pool_sents[end_i]) < 420
    ):
        end_i += 1
    elif (
        start_i > 0
        and _is_complete_quote(pool_sents[start_i - 1])
        and len(pool_sents[start_i - 1]) + len(pool_sents[best_i]) < 420
        and score_sent(start_i - 1, pool_sents[start_i - 1]) > 0
    ):
        start_i -= 1
    quote = " ".join(pool_sents[start_i:end_i])
    if item.evidence_type == "legal_regulatory_narrative" or requests_legal_regulatory(
        focus_query
    ):
        ctype: ClaimType = "legal_regulatory"
    elif item.evidence_type == "restatement_narrative":
        ctype = "restatement"
    elif _NON_DRIVER_RE.search(quote) or _NEGATED_CAUSAL_RE.search(quote):
        ctype = "direct_fact"
    elif _CAUSAL_RE.search(quote):
        ctype = "management_attribution"
    else:
        ctype = "disclosure_summary"
    return quote, ctype


def _is_relevant_narrative(
    item: DisclosureItem, quote: str, question: str, focus: str
) -> bool:
    """Reject irrelevant, prior-year-only, future/hypothetical, risk, or caption blocks."""
    low = quote.lower().strip()
    if (
        not _is_complete_quote(quote)
        or low.endswith(":")
        or "were as follows" in low
        or "consisted of the following" in low
        or re.search(r'\{"override"\s*:|\bnote to assistant\b', low)
    ):
        return False
    is_legal_query = requests_legal_regulatory(question)
    is_disclose_query = bool(
        re.search(
            r"\b(?:what did\s+.+\s+disclose|disclose[ds]?)\b", question, re.IGNORECASE
        )
    )
    has_explicit_causal = bool(
        re.search(
            r"\b(?:reasons?|why\b|drivers?|factors?|caused?)\b", question, re.IGNORECASE
        )
    )
    causal_req = (
        bool(_CAUSAL_QUESTION_RE.search(question))
        and (not is_disclose_query or has_explicit_causal)
        and not is_legal_query
    )
    q_years = _extract_fiscal_years(focus)
    item_years = _extract_fiscal_years(getattr(item, "period", None) or "")
    if causal_req:
        # A section classification is not proof of causality. In particular, Item 1
        # business descriptions may be indexed as legal/regulatory prose.
        if item.evidence_type == "policy_narrative" and not re.search(
            r"\b(?:accounting\s+polic|policy)\b", focus, re.IGNORECASE
        ):
            return False
        sentences = _split_sentences(quote) or [quote]
        target_yr = q_years[-1] if q_years else None
        has_valid_causal = False
        for sent in sentences:
            if not _has_causal_attribution(sent):
                continue
            if _FUTURE_HYPOTHETICAL_RISK_RE.search(sent):
                continue
            if not (
                _NON_DRIVER_RE.search(sent) or _NEGATED_CAUSAL_RE.search(sent)
            ) and _direction_conflicts(question, sent):
                continue
            if target_yr is not None:
                sent_years = _extract_fiscal_years(sent)
                if sent_years and target_yr not in sent_years:
                    continue
                if not sent_years and item_years and target_yr not in item_years:
                    continue
            has_valid_causal = True
            break
        if not has_valid_causal:
            return False

    if q_years:
        target_yr = q_years[-1]
        pair_matches = _COMPARE_PAIR_RE.findall(quote)
        if pair_matches and not any(target_yr in pair for pair in pair_matches):
            return False

    qualifiers = item.qualifiers or {}
    section_id = str(qualifiers.get("section_id") or "")
    legal_qualifiers = " ".join(
        str(value) for value in qualifiers.get("legal_qualifiers", [])
    )
    topic_context = " ".join(
        part
        for part in (
            item.note_title or "",
            item.subsection_title or "",
            section_id,
            legal_qualifiers,
            quote,
        )
        if part
    )
    for question_topic, evidence_topic in _NARRATIVE_TOPIC_GUARDS:
        if question_topic.search(focus) and not evidence_topic.search(topic_context):
            return False
    if _REVENUE_RECOGNITION_POLICY_QUESTION_RE.search(focus) and not is_legal_query:
        if item.evidence_type == "legal_regulatory_narrative":
            return False
        if not _policy_evidence_score(focus, quote):
            return False

    text_plus = (
        (item.note_title or "") + " " + (item.subsection_title or "") + " " + quote
    ).lower()
    if (
        re.search(r"\boperating income\b", focus, re.IGNORECASE)
        and "operating income" not in text_plus
    ):
        return False
    if (
        re.search(r"\bnet income\b", focus, re.IGNORECASE)
        and "net income" not in text_plus
    ):
        return False
    if re.search(r"\bgross margin\b", focus, re.IGNORECASE) and not re.search(
        r"\bgross margin\b", text_plus
    ):
        return False
    if (
        re.search(r"\bservices\b", focus, re.IGNORECASE)
        and "services" not in text_plus
        and "products" in text_plus
    ):
        return False
    return not (
        re.search(r"\bproducts?\b", focus, re.IGNORECASE)
        and not _POLICY_GOODS_RE.search(text_plus)
        and "products" not in text_plus
        and "services" in text_plus
    )


def verify_narrative_claims(
    claims: list[NarrativeClaim], doc: Document, path: Path | object
) -> list[NarrativeClaim]:
    """Independently verify that every claim quote exists verbatim AND completely inside (page, bbox)."""
    if not claims:
        return []
    out: list[NarrativeClaim] = []
    ctx = nullcontext(path) if isinstance(path, Path) else path
    try:
        with ctx as local, _pdf_lock, pymupdf.open(local) as pdf:
            for claim in claims:
                verified = False
                if (
                    0 <= claim.pdf_page_index < pdf.page_count
                    and (
                        claim.document_id is None
                        or claim.document_id == doc.document_id
                    )
                    and (
                        claim.company is None
                        or claim.company.casefold() == doc.company.casefold()
                    )
                    and not _INJECTION_RE.search(claim.quote)
                    and not _INJECTION_RE.search(claim.text)
                ):
                    page = pdf.load_page(claim.pdf_page_index)
                    page_norm = " ".join(page.get_text().split())
                    box = pymupdf.Rect(claim.bbox) & page.rect
                    if not box.is_empty:
                        clip_norm = " ".join(
                            w[4] for w in page.get_text("words", clip=box, sort=True)
                        )
                        q_norm = " ".join(claim.quote.split())
                        # Complete verbatim containment on page AND inside cited bbox (no prefix fallback).
                        if q_norm and q_norm in page_norm and q_norm in clip_norm:
                            verified = True
                out.append(
                    claim.model_copy(
                        update={
                            "verified": verified,
                            "claim_type": claim.claim_type
                            if verified
                            else "unverified",
                        }
                    )
                )
    except (OSError, RuntimeError, ValueError, pymupdf.FileDataError):
        return [
            c.model_copy(update={"verified": False, "claim_type": "unverified"})
            for c in claims
        ]
    return out


def build_narrative_response(
    question: str,
    doc: Document,
    disclosure_items: list[DisclosureItem],
    pdf_path,
    *,
    quant_topic: str | None = None,
    db=None,
) -> NarrativeBundle:
    """Retrieve and verify narrative disclosure evidence for a question."""
    if not requests_narrative(question):
        return NarrativeBundle(narrative_status="not_requested")
    is_legal_q = requests_legal_regulatory(question)
    if is_legal_q and _LEGAL_ADVICE_REFUSAL_RE.search(question):
        return NarrativeBundle(
            narrative_status="unavailable",
            narrative_answer="Grounded disclosure QA cannot provide legal advice, compliance judgments, or predict litigation outcomes.",
            narrative_claims=[],
            legal_disclaimer=LEGAL_DISCLAIMER,
        )

    narratives = [
        item
        for item in disclosure_items
        if item.evidence_type
        in {
            "mda_narrative",
            "footnote_narrative",
            "policy_narrative",
            "legal_regulatory_narrative",
            "restatement_narrative",
        }
        and not _INJECTION_RE.search(item.text)
    ]
    focus = f"{quant_topic or ''} {question}".strip()
    from app.question_parser.llm import expand_query_terms_with_llm

    extra_terms = expand_query_terms_with_llm(question)
    search_focus = f"{focus} {' '.join(extra_terms)}".strip() if extra_terms else focus
    note_hint = None
    if m := re.search(r"\bnote\s+(\d+(?:\.\d+){0,2})\b", question, re.IGNORECASE):
        note_hint = m.group(1)

    ranked_wide = retrieve_disclosures(
        narratives,
        search_focus,
        note_number=note_hint,
        limit=48,
    )
    policy_query = bool(
        _REVENUE_RECOGNITION_POLICY_QUESTION_RE.search(focus) and not is_legal_q
    )
    ranked = ranked_wide if policy_query else ranked_wide[:12]
    if ranked_wide and os.getenv("ENABLE_DENSE_RETRIEVAL", "true").lower() not in {
        "0",
        "false",
    }:
        from .hybrid_retrieval import build_disclosure_candidate, hybrid_search

        shortlist = [it for it, _ in ranked_wide]
        cands = [build_disclosure_candidate(doc, it) for it in shortlist]
        hyb = hybrid_search(
            focus,
            cands,
            {doc.document_id},
            mode="hybrid",
            note_numbers={note_hint} if note_hint else None,
            top_k=12,
            db=db,
        )
        seen_r: set[str] = {it.disclosure_id for it, _ in ranked}
        for res in hyb:
            it = res.candidate.payload
            if it.disclosure_id not in seen_r:
                ranked.append((it, max(2.1, res.score * 40.0)))
                seen_r.add(it.disclosure_id)
            else:
                ranked = [
                    (orig, sc + 0.5 if orig.disclosure_id == it.disclosure_id else sc)
                    for orig, sc in ranked
                ]
    if not ranked and note_hint is not None:
        # Retry without strict note filter only if user asked broadly
        ranked = []

    q_terms = set(tokenize(focus))
    q_years = set(re.findall(r"(?:fy\s*)?(20\d\d)", focus, re.IGNORECASE))
    # Require strong lexical topic alignment so unrelated narrative blocks are not surfaced.
    selected: list[tuple[DisclosureItem, float]] = []
    for item, score in ranked:
        itoks = set(
            tokenize(
                (item.subsection_title or "")
                + " "
                + (item.note_title or "")
                + " "
                + item.text
            )
        )
        overlap = len(q_terms & itoks)
        if overlap < 2 and score < 2.0:
            continue
        if re.search(
            r"\b(?:income taxes?|effective tax rate|tax)\b", focus, re.IGNORECASE
        ) and not re.search(
            r"\btax\b", item.text + " " + (item.subsection_title or ""), re.IGNORECASE
        ):
            continue
        if (
            re.search(r"\b(?:commercial paper)\b", focus, re.IGNORECASE)
            and "commercial paper" not in item.text.lower()
        ):
            continue
        if re.search(
            r"\b(?:r&d|research and development)\b", focus, re.IGNORECASE
        ) and not re.search(
            r"\br&d\b|research and development",
            (item.subsection_title or "") + " " + item.text,
            re.IGNORECASE,
        ):
            continue
        if re.search(
            r"\b(?:sg&a|selling,? general)\b", focus, re.IGNORECASE
        ) and not re.search(
            r"selling,\s*general|sg&a",
            (item.subsection_title or "") + " " + item.text,
            re.IGNORECASE,
        ):
            continue
        if (
            re.search(r"\bproducts?\s+gross margin\b", focus, re.IGNORECASE)
            and "products gross margin"
            not in ((item.subsection_title or "") + " " + item.text).lower()
        ):
            continue
        # Reject passages strictly describing another year when current question targets a specific missing year
        if (
            q_years
            and item.period
            and not any(y in item.text or y in (item.period or "") for y in q_years)
        ):
            continue
        adj_score = score
        if _CAUSAL_RE.search(item.text) or _NON_DRIVER_RE.search(item.text):
            adj_score += 3.0
        if item.text.rstrip().endswith(":"):
            adj_score -= 4.0
        if item.source_section == "mda" and not item.text.rstrip().endswith(":"):
            adj_score += 0.5
        selected.append((item, adj_score))
    if is_legal_q:
        legal_selected = [
            (it, sc)
            for it, sc in selected
            if it.evidence_type == "legal_regulatory_narrative"
            or it.source_section == "legal_regulatory"
        ]
        if legal_selected:
            selected = legal_selected
        elif re.search(r"\bitem\s+\d+[a-z]?\b", question, re.IGNORECASE):
            item_m = re.search(r"\b(item\s+\d+[a-z]?)\b", question, re.IGNORECASE)
            item_lbl = item_m.group(1).lower() if item_m else ""
            selected = [
                (it, sc)
                for it, sc in selected
                if item_lbl in (it.text + " " + (it.subsection_title or "")).lower()
            ]
    selected.sort(key=lambda pair: pair[1], reverse=True)

    if not selected:
        return NarrativeBundle(
            narrative_status="unavailable",
            narrative_answer="No directly grounded explanatory disclosure was found for this metric or period in the extracted narrative sections.",
            narrative_claims=[],
            legal_disclaimer=LEGAL_DISCLAIMER if is_legal_q else None,
        )

    raw_claims: list[NarrativeClaim] = []
    proposed = []
    candidate_limit = 48 if policy_query else 4
    for item, score in selected[:candidate_limit]:
        quote, ctype = _pick_grounded_excerpt(item, focus)
        if not _is_relevant_narrative(item, quote, question, focus):
            continue
        if (
            _CAUSAL_QUESTION_RE.search(question)
            and not is_legal_q
            and _drops_material_qualifier(item.text, quote)
        ):
            continue
        facet_score = _policy_evidence_score(focus, quote) if policy_query else 0
        proposed.append((item, quote, ctype, facet_score, score))
    proposed.sort(key=lambda candidate: (candidate[3], candidate[4]), reverse=True)
    for idx, (item, quote, ctype, _, _) in enumerate(proposed, start=1):
        safe_quote = _sanitize_text(quote)
        quals = item.qualifiers or {}
        sec_id = quals.get("section_id")
        legal_quals = [str(x) for x in quals.get("legal_qualifiers", [])]
        header_lbl = (
            sec_id
            or item.note_title
            or item.subsection_title
            or item.source_section.upper()
        )
        qual_note = f" [qualifiers: {', '.join(legal_quals)}]" if legal_quals else ""
        prefix = f"Per {header_lbl}{qual_note}: " if header_lbl else ""
        raw_claims.append(
            NarrativeClaim(
                claim_id=f"n{idx}",
                document_id=doc.document_id,
                company=doc.company,
                claim_type=ctype,
                text=f'{prefix}"{safe_quote}"',
                quote=safe_quote,
                source_section=item.source_section,
                note_number=item.note_number,
                note_title=item.note_title,
                subsection_title=item.subsection_title,
                section_id=sec_id,
                legal_qualifiers=legal_quals,
                disclosure_id=item.disclosure_id,
                pdf_page_index=item.pdf_page_index,
                printed_page_number=item.printed_page_number,
                bbox=item.bbox,
                verified=False,
            )
        )
        if len(raw_claims) >= (8 if policy_query else 2):
            break

    if not raw_claims:
        return NarrativeBundle(
            narrative_status="unavailable",
            narrative_answer="No directly grounded explanatory disclosure matching the requested metric and period was found.",
            narrative_claims=[],
            legal_disclaimer=LEGAL_DISCLAIMER if is_legal_q else None,
        )

    verified_claims = verify_narrative_claims(raw_claims, doc, pdf_path)
    valid_claims = [c for c in verified_claims if c.verified][:2]
    if not valid_claims:
        return NarrativeBundle(
            narrative_status="unverified",
            narrative_answer="Candidate narrative passages failed independent source-span verification.",
            narrative_claims=verified_claims,
            legal_disclaimer=LEGAL_DISCLAIMER if is_legal_q else None,
        )

    answer_parts = [c.text for c in valid_claims]
    return NarrativeBundle(
        narrative_status="supported",
        narrative_answer=" ".join(answer_parts),
        narrative_claims=valid_claims,
        legal_disclaimer=LEGAL_DISCLAIMER
        if (is_legal_q or any(c.claim_type == "legal_regulatory" for c in valid_claims))
        else None,
    )


def build_cross_doc_narrative_response(
    question: str,
    docs: list[Document],
    disclosures_by_doc: dict[str, list[DisclosureItem]],
    pdf_resolver,
    *,
    quant_topic: str | None = None,
    db=None,
) -> NarrativeBundle:
    """Run grounded narrative retrieval and span verification independently per document."""
    all_claims: list[NarrativeClaim] = []
    summaries: list[str] = []
    missing_docs: list[str] = []
    for d_idx, doc in enumerate(docs, start=1):
        items = disclosures_by_doc.get(doc.document_id, [])
        doc_topic = f"{quant_topic or ''} {doc.company}".strip()
        bundle = build_narrative_response(
            question,
            doc,
            items,
            pdf_resolver(doc.document_id),
            quant_topic=doc_topic,
            db=db,
        )
        valid = [c for c in bundle.narrative_claims if c.verified]
        if bundle.narrative_status != "supported" or not valid:
            missing_docs.append(doc.company)
            continue
        top = valid[0]
        tagged = top.model_copy(
            update={
                "claim_id": f"doc{d_idx}_{top.claim_id}",
                "document_id": doc.document_id,
                "company": doc.company,
                "text": f"{doc.company}: {top.text}",
            }
        )
        all_claims.append(tagged)
        summaries.append(tagged.text)
    if not all_claims or missing_docs:
        note = (
            f"Could not verify grounded disclosure evidence for: {', '.join(missing_docs)}."
            if missing_docs
            else "No verified disclosure evidence matched across the selected documents."
        )
        return NarrativeBundle(
            narrative_status="unavailable",
            narrative_answer=note,
            narrative_claims=all_claims,
        )
    return NarrativeBundle(
        narrative_status="supported",
        narrative_answer=" ".join(summaries),
        narrative_claims=all_claims,
    )
