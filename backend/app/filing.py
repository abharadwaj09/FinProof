"""Identify a registrant from SEC cover evidence, independently of upload metadata."""

import re

FORM = re.compile(r"\bform\s+(10-K|20-F|40-F)\b", re.IGNORECASE)


def cover(pages):
    for text in pages[:30]:
        lines = [" ".join(line.split()).strip("_ ") for line in text.splitlines()]
        lines = [line for line in lines if line]
        form = FORM.search(" ".join(lines))
        if not form or not re.search(
            r"securities and exchange commission", " ".join(lines), re.IGNORECASE
        ):
            continue
        for i, line in enumerate(lines):
            if i and re.search(
                r"exact name of (?:the )?registrant", line, re.IGNORECASE
            ):
                name = lines[i - 1]
                if re.match(r"[A-Za-z]", name) and len(name) <= 150:
                    return name, form[1].upper()
        for i, line in enumerate(lines[:-1]):
            if re.search(r"commission file (?:no\.?|number).*\d", line, re.IGNORECASE):
                name = lines[i + 1]
                if len(name) <= 150 and re.search(
                    r"\b(?:inc|corp|corporation|company|co|limited|plc)\.?$",
                    name,
                    re.IGNORECASE,
                ):
                    return name, form[1].upper()
    return "", None


def caption(text):
    return " ".join(
        [" ".join(line.split()) for line in text.splitlines() if line.strip()][:10]
    )


def currency(header, text, form):
    if re.search(
        r"\b(?:CAD|AUD|EUR|GBP|INR|Canadian|Australian|crore|lakh)\b|[₹€£]",
        header,
        re.IGNORECASE,
    ):
        return None
    if re.search(r"\bUSD\b|U\.?S\.?\s*(?:dollars|\$)", header, re.IGNORECASE):
        return "USD"
    if form == "10-K" and ("$" in text or "dollars" in header.lower()):
        return "USD"
    return None
