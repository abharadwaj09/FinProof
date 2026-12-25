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
    for text in pages[:5]:
        if re.search("integrated annual report", text, re.IGNORECASE):
            signed = re.search(
                r"^For ([A-Za-z][A-Za-z &.]+ Limited) *$", text, re.MULTILINE
            )
            if signed:
                return signed[1], "integrated annual report"
        if re.search(r"\bannual report and accounts\b", text, re.IGNORECASE):
            flat = " ".join(text.split())
            m = re.search(
                r"\b(?:of\s+the|of)\s+([A-Z][A-Za-z0-9&.,' -]{1,60}?)\s+Annual Report and Accounts\b",
                flat,
            )
            if m:
                cand = re.sub(
                    r"^(?:the)\s+", "", m.group(1).strip(), flags=re.IGNORECASE
                )
                if cand and len(cand) <= 80:
                    return cand, "annual report and accounts"
    return "", None


def caption(text):
    return " ".join(
        [" ".join(line.split()) for line in text.splitlines() if line.strip()][:10]
    )


def currency(header, text, form):
    if re.search(r"(?:₹|INR)\s*crore\b", header, re.IGNORECASE) and not re.search(
        r"USD|\$", header
    ):
        return "INR"
    has_eur = bool(re.search(r"€|\bEUR\b|\beuros?\b", header, re.IGNORECASE))
    has_gbp = bool(
        re.search(r"£|\bGBP\b|\bpounds?\s+sterling\b", header, re.IGNORECASE)
    )
    has_usd = bool(
        re.search(r"\$|\bUSD\b|U\.?S\.?\s*(?:dollars|\$)", header, re.IGNORECASE)
    )
    has_other = bool(
        re.search(
            r"\b(?:CAD|AUD|INR|Canadian|Australian|crore|lakh)\b|₹",
            header,
            re.IGNORECASE,
        )
    )
    if has_eur and not (has_gbp or has_usd or has_other):
        return "EUR"
    if has_gbp and not (has_eur or has_usd or has_other):
        return "GBP"
    if has_eur or has_gbp or has_other:
        return None
    if re.search(r"\bUSD\b|U\.?S\.?\s*(?:dollars|\$)", header, re.IGNORECASE):
        return "USD"
    if form == "10-K" and ("$" in text or "dollars" in header.lower()):
        return "USD"
    return None


def basis(pages: list[str], form: str | None = None) -> str:
    """Detect the authoritative accounting basis stated in the filing without guessing."""
    us_gaap = False
    ifrs = False
    ind_as = False
    us_gaap_re = re.compile(
        r"\b(?:u\.?\s*s\.?\s+gaap|generally accepted accounting principles in the united states|"
        r"accounting principles generally accepted in the united states|"
        r"u\.?\s*s\.?\s+generally accepted accounting principles)\b",
        re.IGNORECASE,
    )
    for text in pages[: min(len(pages), 140)]:
        low = " ".join(text.split())
        if us_gaap_re.search(low):
            us_gaap = True
        if re.search(
            r"\b(?:ind\s+as|indian accounting standards)\b", low, re.IGNORECASE
        ):
            ind_as = True
        if re.search(
            r"\b(?:international financial reporting standards|ifrs)\b",
            low,
            re.IGNORECASE,
        ):
            ifrs = True
    # Check financial statement / Note 1 pages beyond page 140 (e.g., Infosys integrated reports).
    if len(pages) > 140 and not us_gaap:
        for text in pages[140 : min(len(pages), 330)]:
            low = " ".join(text.split())
            if us_gaap_re.search(low):
                us_gaap = True
            if re.search(
                r"\b(?:ind\s+as|indian accounting standards)\b", low, re.IGNORECASE
            ):
                ind_as = True
            if re.search(
                r"\b(?:international financial reporting standards|ifrs)\b",
                low,
                re.IGNORECASE,
            ):
                ifrs = True
    if us_gaap and not ifrs and not ind_as:
        return "US GAAP"
    if ind_as and form == "integrated annual report":
        return "Ind AS"
    if ifrs and not us_gaap:
        return "IFRS"
    if us_gaap and form in {"10-K", "40-F"}:
        # 10-K filings occasionally reference IFRS comparisons in footnotes while reporting US GAAP.
        return "US GAAP"
    if ifrs and form == "20-F":
        return "IFRS"
    return "unspecified"


def has_consolidated_note(pages: list[str], form: str | None = None) -> bool:
    """Confirm when a 10-K Item 8 explicitly states its primary statements are consolidated."""
    if form != "10-K":
        return False
    for text in pages[: min(len(pages), 140)]:
        if re.search(
            r"\bour consolidated financial statements\b|\bconsolidated financial statements of\b",
            text,
            re.IGNORECASE,
        ):
            return True
    return False
