"""Conservative links from extracted row labels to the filing's own text."""

import re

from pydantic import BaseModel

NUMBER = r"[1-9]\d?(?:\.\d{1,2}){0,2}"
GROUP = rf"{NUMBER}(?:(?:,\s*(?:and )?| and | & ){NUMBER})*"
INLINE = re.compile(rf"\bnotes?\s+({GROUP})(?![\d.])", re.IGNORECASE)
COLUMN = re.compile(rf"\s({GROUP})$")
MARKER = re.compile(r"(?:\([a-z0-9]{1,2}\)|\*{1,3}|[†‡])$")
HEADING = re.compile(
    rf"^(?P<prefix>Note )?(?P<number>{NUMBER})(?:\.|:)?[ \t\xa0]+[A-Z][^\n]{{1,115}}$",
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
                Footnote(marker=token, pdf_page_index=index, excerpt=lines[0][:260])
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
                and not heading[0].startswith(number + ".")
            ):
                continue
            end = HEADING.search(text, heading.end())
            excerpt = text[heading.start() : end.start() if end else None][:260].strip()
            matches[number].append((i, excerpt))
    for number, targets in matches.items():
        note = Footnote(marker=f"Note {number}")
        if len(targets) == 1:
            note.pdf_page_index, note.excerpt = targets[0]
        result.append(note)
    return result
