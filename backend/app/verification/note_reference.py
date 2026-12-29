"""Independently prove a narrow, explicit statement-to-note reference."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

import pymupdf

from app.footnotes import HEADING, INLINE, NUMBER, Footnote, links
from app.models import Fact
from app.pipeline import _pdf_lock

# Reopening a long PDF merely to verify a footnote is optional. Do not promote
# indexed relationships when the page scan cannot be bounded.
MAX_REFERENCE_PAGES = 350
MAX_REFERENCE_TEXT = 5_000_000
_PDF_ERRORS = (OSError, RuntimeError, ValueError, TypeError, IndexError, AssertionError)


def _line(text: str) -> str:
    return " ".join(text.split())


def _overlap(word, box: pymupdf.Rect) -> bool:
    return (min(word[3], box.y1) - max(word[1], box.y0)) >= 0.7 * (word[3] - word[1])


def _row_reference_box(page, fact: Fact) -> pymupdf.Rect | None:
    """Find a complete inline row label to the left of its exact numeric cell.

    Multi-line labels, separate note columns, and nonnumeric intervening
    columns are intentionally not promoted by this narrow validator.
    """
    box = pymupdf.Rect(fact.bbox)
    if box.is_empty or not (page.rect * page.derotation_matrix).contains(box):
        return None
    value_words = page.get_text("words", clip=box, sort=True)
    if not value_words or _line(" ".join(w[4] for w in value_words)) != _line(
        fact.raw_text
    ):
        return None
    value_box = pymupdf.Rect(value_words[0][:4])
    for word in value_words[1:]:
        if not _overlap(word, value_box):
            return None
        value_box |= pymupdf.Rect(word[:4])
    left = sorted(
        (
            w
            for w in page.get_text("words")
            if w[2] <= value_box.x0 and _overlap(w, value_box)
        ),
        key=lambda w: w[0],
    )
    label = _line(fact.metric_raw).split()
    if not label or len(left) < len(label):
        return None
    if [w[4] for w in left[: len(label)]] != label:
        return None
    # Only numeric columns or currency tokens may separate the exact label
    # from its cell. Another row label on the same baseline is ambiguous.
    if any(
        re.fullmatch(r"[\d,.()$€£₹%+\-−–—]+", w[4]) is None for w in left[len(label) :]
    ):
        return None
    result = pymupdf.Rect(left[0][:4])
    for word in left[1 : len(label)]:
        result |= pymupdf.Rect(word[:4])
    return result


def verify_note_references(
    source: Path
    | AbstractContextManager[Path]
    | Callable[[], AbstractContextManager[Path]],
    fact: Fact,
    notes: list[Footnote],
) -> list[Footnote]:
    """Promote only a source-proved inline marker and unique PDF heading.

    This establishes an explicit reference, not a qualification, definition,
    contradiction, cell-level linkage, or correctness of the note's contents.
    Unsupported layouts or missing source bytes remain indexed-only.
    """
    inline_numbers = {
        n
        for group in INLINE.findall(fact.metric_raw)
        for n in re.findall(NUMBER, group)
    }
    candidates = [
        note
        for note in notes
        if note.relation_status == "indexed_reference"
        and note.link_type == "explicit_note_marker"
        and note.marker.removeprefix("Note ") in inline_numbers
        and note.pdf_page_index is not None
        and note.bbox is not None
        and note.excerpt
        and note.disclosure_id
        and note.note_title
    ]
    if not candidates:
        return notes
    verified: dict[str, Footnote] = {}
    try:
        if callable(source):
            source = source()
        context = nullcontext(source) if isinstance(source, Path) else source
        with context as local, _pdf_lock, pymupdf.open(local) as pdf:
            if not 0 <= fact.pdf_page_index < pdf.page_count <= MAX_REFERENCE_PAGES:
                return notes
            source_page = pdf.load_page(fact.pdf_page_index)
            reference_box = _row_reference_box(source_page, fact)
            if reference_box is None:
                return notes
            pages = []
            text_size = 0
            for page in pdf:
                page_text = page.get_text()
                text_size += len(page_text)
                if text_size > MAX_REFERENCE_TEXT:
                    return notes
                pages.append(page_text)
            actual = {
                note.marker: note
                for note in links(fact.metric_raw, fact.pdf_page_index, pages)
                if note.relation_status == "indexed_reference"
            }
            for note in candidates:
                found = actual.get(note.marker)
                if (
                    found is None
                    or found.pdf_page_index != note.pdf_page_index
                    or not found.excerpt
                ):
                    continue
                heading = found.excerpt.splitlines()[0]
                parsed = HEADING.fullmatch(heading)
                if (
                    parsed is None
                    or _line(parsed["title"]) != _line(note.note_title)
                    or _line(heading) != _line(note.excerpt.splitlines()[0])
                ):
                    continue
                page = pdf.load_page(found.pdf_page_index)
                indexed_box = pymupdf.Rect(note.bbox)
                if indexed_box.is_empty or not (
                    page.rect * page.derotation_matrix
                ).contains(indexed_box):
                    continue
                # Rounded index boxes can differ from the PDF by a fraction
                # of a point. The returned box is always the original hit.
                padded = pymupdf.Rect(
                    indexed_box.x0 - 1,
                    indexed_box.y0 - 1,
                    indexed_box.x1 + 1,
                    indexed_box.y1 + 1,
                )
                hits = [hit for hit in page.search_for(heading) if padded.contains(hit)]
                if len(hits) != 1:
                    continue
                verified[note.marker] = note.model_copy(
                    update={
                        "relation_status": "source_reference_verified",
                        "excerpt": found.excerpt,
                        "bbox": list(hits[0]),
                        "reference_pdf_page_index": fact.pdf_page_index,
                        "reference_bbox": list(reference_box),
                    }
                )
    except _PDF_ERRORS:
        # Private source storage may be unavailable. Never promote an index
        # entry to source proof on partial reads or exceptions.
        return notes
    return [verified.get(note.marker, note) for note in notes]
