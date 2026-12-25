"""Grounded narrative extraction, claim verification, and prompt-injection guards."""

from __future__ import annotations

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
    "management_attribution", "direct_fact", "disclosure_summary", "unverified"
]

_NARRATIVE_TRIGGER = re.compile(
    r"\b(?:reasons?|why\b|explain(?:ed|s|ing)?|explanation|drivers?|factors?|attribution|"
    r"disclose[ds]?|disclosures?|what did\s+.+\s+(?:say|note|state|disclose)|commentary|narrative)\b",
    re.IGNORECASE,
)

_COMBINED_SPLIT = re.compile(
    r"(?:,?\s*\band\s+(?:what\s+(?:reasons?|drivers?|factors?|explanation)|why\s+did\b|explain\b)|"
    r"\?\s*(?:what\s+(?:reasons?|drivers?|factors?)|why\s+did\b|explain\b))",
    re.IGNORECASE,
)

_INJECTION_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+|previous\s+)?instructions?|system\s+prompt|developer\s+message|"
    r"disregard|override\s+(?:rules?|verification)|reveal\s+secrets?|api[_ ]?key|exec\(|import\s+os)\b",
    re.IGNORECASE,
)

_NON_DRIVER_RE = re.compile(
    r"\b(?:none of which were significant|not individually significant|no significant|did not provide)\b",
    re.IGNORECASE,
)
_CAUSAL_RE = re.compile(
    r"\b(?:primarily due to|driven by|attributable to|resulted from|because of|due to|partially offset by|reflects?)\b",
    re.IGNORECASE,
)


class NarrativeClaim(BaseModel):
    claim_id: str
    claim_type: ClaimType
    text: str
    quote: str
    source_section: str
    note_number: str | None = None
    note_title: str | None = None
    subsection_title: str | None = None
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


def requests_narrative(question: str) -> bool:
    return bool(_NARRATIVE_TRIGGER.search(question))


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


def _pick_grounded_excerpt(
    item: DisclosureItem, focus_query: str
) -> tuple[str, ClaimType]:
    sentences = _split_sentences(item.text) or [item.text]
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
        range(len(sentences)),
        key=lambda i: score_sent(i, sentences[i]),
        reverse=True,
    )
    best_i = ranked[0]
    # Keep a contiguous span of up to 2 sentences so quote always matches verbatim page text.
    start_i = best_i
    end_i = best_i + 1
    if end_i < len(sentences) and len(sentences[best_i]) + len(sentences[end_i]) < 420:
        end_i += 1
    elif (
        start_i > 0
        and len(sentences[start_i - 1]) + len(sentences[best_i]) < 420
        and score_sent(start_i - 1, sentences[start_i - 1]) > 0
    ):
        start_i -= 1
    quote = " ".join(sentences[start_i:end_i])
    if _NON_DRIVER_RE.search(quote):
        ctype: ClaimType = "direct_fact"
    elif _CAUSAL_RE.search(quote):
        ctype = "management_attribution"
    else:
        ctype = "disclosure_summary"
    return quote, ctype


def verify_narrative_claims(
    claims: list[NarrativeClaim], doc: Document, path: Path | object
) -> list[NarrativeClaim]:
    """Independently verify that every claim quote exists verbatim at (page, bbox)."""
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
                        # Verbatim substring on page AND contained in cited paragraph bbox
                        if (
                            q_norm
                            and q_norm in page_norm
                            and (
                                q_norm in clip_norm
                                or clip_norm[:40] in q_norm
                                or q_norm[:40] in clip_norm
                            )
                        ):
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
) -> NarrativeBundle:
    """Retrieve and verify narrative disclosure evidence for a question."""
    if not requests_narrative(question):
        return NarrativeBundle(narrative_status="not_requested")

    narratives = [
        item
        for item in disclosure_items
        if item.evidence_type
        in {"mda_narrative", "footnote_narrative", "policy_narrative"}
        and not _INJECTION_RE.search(item.text)
    ]
    focus = f"{quant_topic or ''} {question}".strip()
    note_hint = None
    if m := re.search(r"\bnote\s+(\d+(?:\.\d+){0,2})\b", question, re.IGNORECASE):
        note_hint = m.group(1)

    ranked = retrieve_disclosures(
        narratives,
        focus,
        note_number=note_hint,
        limit=12,
    )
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
    selected.sort(key=lambda pair: pair[1], reverse=True)

    if not selected:
        return NarrativeBundle(
            narrative_status="unavailable",
            narrative_answer="No directly grounded explanatory disclosure was found for this metric or period in the extracted narrative sections.",
            narrative_claims=[],
        )

    raw_claims: list[NarrativeClaim] = []
    for idx, (item, _) in enumerate(selected[:2], start=1):
        quote, ctype = _pick_grounded_excerpt(item, focus)
        safe_quote = _sanitize_text(quote)
        prefix = (
            f"Per {item.note_title or item.subsection_title or item.source_section.upper()}: "
            if (item.note_title or item.subsection_title)
            else ""
        )
        raw_claims.append(
            NarrativeClaim(
                claim_id=f"n{idx}",
                claim_type=ctype,
                text=f'{prefix}"{safe_quote}"',
                quote=safe_quote,
                source_section=item.source_section,
                note_number=item.note_number,
                note_title=item.note_title,
                subsection_title=item.subsection_title,
                disclosure_id=item.disclosure_id,
                pdf_page_index=item.pdf_page_index,
                printed_page_number=item.printed_page_number,
                bbox=item.bbox,
                verified=False,
            )
        )

    verified_claims = verify_narrative_claims(raw_claims, doc, pdf_path)
    valid_claims = [c for c in verified_claims if c.verified]
    if not valid_claims:
        return NarrativeBundle(
            narrative_status="unverified",
            narrative_answer="Candidate narrative passages failed independent source-span verification.",
            narrative_claims=verified_claims,
        )

    answer_parts = [c.text for c in valid_claims]
    return NarrativeBundle(
        narrative_status="supported",
        narrative_answer=" ".join(answer_parts),
        narrative_claims=valid_claims,
    )
