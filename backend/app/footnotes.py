"""Conservative links from extracted row labels to the filing's own text."""

import re
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

if TYPE_CHECKING:
    from .models import DisclosureItem, FactDisclosureLink

NUMBER = r"[1-9]\d?(?:\.\d{1,2}){0,2}"
GROUP = rf"{NUMBER}(?:(?:,\s*(?:and )?| and | & ){NUMBER})*"
INLINE = re.compile(rf"\bnotes?\s+({GROUP})(?![\d.])", re.IGNORECASE)
COLUMN = re.compile(rf"\s({GROUP})$")
MARKER = re.compile(r"(?:\([a-z0-9]{1,2}\)|\*{1,3}|[†‡])$")
HEADING = re.compile(
    rf"^(?P<prefix>(?i:note)[ \t]+)?(?P<number>{NUMBER})(?:[.:]|[ \t]*[-–—])?"
    rf"[ \t\xa0]+(?P<title>[A-Z][^\n]{{1,115}})$",
    re.MULTILINE,
)
SECTION = re.compile(
    r"(?im)^(?:\d+\. )?notes to (?:the )?(?:consolidated )?financial statements\s*$"
)


class Footnote(BaseModel):
    marker: str
    pdf_page_index: int | None = None
    excerpt: str | None = None
    note_title: str | None = None
    link_type: str | None = None
    disclosure_id: str | None = None
    bbox: list[float] | None = None
    relation_status: Literal[
        "indexed_reference",
        "source_reference_verified",
        "topic_candidate",
        "unresolved_marker",
    ] = "unresolved_marker"
    reference_pdf_page_index: int | None = None
    reference_bbox: list[float] | None = None


def links(label: str, index: int, pages: list[str]) -> list[Footnote]:
    if not 0 <= index < len(pages):
        return []
    page = pages[index]
    groups = INLINE.findall(label)
    if re.search(r"(?im)^notes?\s*$", page[:1000]) and (column := COLUMN.search(label)):
        groups.append(column[1])
    numbers = dict.fromkeys(n for group in groups for n in re.findall(NUMBER, group))
    result = []
    if marker := MARKER.search(label):
        token = marker[0]
        lines = re.findall(rf"(?m)^{re.escape(token)}[ \t]+[A-Za-z][^\n]+", page)
        if len(lines) == 1:
            result.append(
                Footnote(
                    marker=token,
                    pdf_page_index=index,
                    excerpt=lines[0][:260],
                    relation_status="indexed_reference",
                )
            )
        else:
            result.append(Footnote(marker=token))
    if not numbers:
        return result
    matches = {n: [] for n in numbers}
    in_notes = False
    for i in range(index + 1, len(pages)):
        text = pages[i]
        if in_notes and re.match(r"(?i)\s*(?:item 9\.|exhibit \d|signatures\b)", text):
            break
        in_notes = in_notes or bool(SECTION.search(text))
        for heading in HEADING.finditer(text):
            number = heading["number"]
            if number not in matches or not (heading["prefix"] or in_notes):
                continue
            if (
                not heading["prefix"]
                and "." not in number
                and not re.match(
                    rf"{re.escape(number)}(?:[.:]|[ \t]+[-–—])", heading[0]
                )
            ):
                continue
            end = HEADING.search(text, heading.end())
            excerpt = text[heading.start() : end.start() if end else None][:260].strip()
            matches[number].append((i, excerpt))
    for number, targets in matches.items():
        note = Footnote(marker=f"Note {number}")
        if len(targets) == 1:
            note.pdf_page_index, note.excerpt = targets[0]
            note.relation_status = "indexed_reference"
        result.append(note)
    return result


def _normalized_title(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def indexed_note_heading(
    note: Footnote, items: list["DisclosureItem"], document_id: str
) -> "DisclosureItem | None":
    """Resolve the indexed marker only to its unique matching note heading.

    A reference to a note is not a reference to arbitrary cells inside that
    note, nor does it independently establish that any passage qualifies a fact.
    """
    if (
        not note.marker.startswith("Note ")
        or note.relation_status != "indexed_reference"
        or note.pdf_page_index is None
        or not note.excerpt
    ):
        return None
    number = note.marker.removeprefix("Note ")
    heading = HEADING.fullmatch(note.excerpt.splitlines()[0])
    if not heading or heading["number"] != number:
        return None
    title = _normalized_title(heading["title"])
    candidates = [
        item
        for item in items
        if item.document_id == document_id
        and item.evidence_type == "footnote_heading"
        and item.source_section in {"notes", "accounting_policies"}
        and item.note_number == number
        and item.pdf_page_index == note.pdf_page_index
        and item.note_title
        and _normalized_title(item.note_title) == title
    ]
    return candidates[0] if len(candidates) == 1 else None


def attach_indexed_note_links(
    notes: list[Footnote],
    rows: list[tuple["FactDisclosureLink", "DisclosureItem"]],
    document_id: str,
) -> list[Footnote]:
    """Recheck stored links against indexed markers at the API boundary.

    Legacy links can point to unrelated note cells or unresolved markers.
    Preserve only exact heading references; topic matching remains discovery
    metadata and cannot become a verified evidence edge.
    """
    result = []
    explicit_items = [
        item for link, item in rows if link.link_type == "explicit_note_marker"
    ]
    for note in notes:
        heading = indexed_note_heading(note, explicit_items, document_id)
        if heading is not None:
            note = note.model_copy(
                update={
                    "note_title": heading.note_title,
                    "link_type": "explicit_note_marker",
                    "disclosure_id": heading.disclosure_id,
                    "bbox": heading.bbox,
                }
            )
        result.append(note)
    # Do not substitute a topical guess for a numbered reference, even when
    # the reference is unresolved. Existing documents may contain stale links.
    if any(note.marker.startswith("Note ") for note in notes):
        return result
    topic_items = {}
    for link, item in rows:
        if (
            link.link_type != "section_topic_match"
            or item.document_id != document_id
            or item.source_section not in {"notes", "accounting_policies"}
            or not item.note_number
        ):
            continue
        previous = topic_items.get(item.note_number)
        if previous is None or (
            previous.evidence_type != "footnote_heading"
            and item.evidence_type == "footnote_heading"
        ):
            topic_items[item.note_number] = item
    for number, item in topic_items.items():
        result.append(
            Footnote(
                marker=f"Note {number}",
                pdf_page_index=item.pdf_page_index,
                excerpt=item.text[:260],
                note_title=item.note_title,
                link_type="section_topic_match",
                disclosure_id=item.disclosure_id,
                bbox=item.bbox,
                relation_status="topic_candidate",
            )
        )
    return result
